<#
  plow_gps.ps1 - Spresense の位置（USBシリアル）を読んで、server.py に送る（段階③）

  使い方（server.py を動かしたまま、別のターミナルで。実装フォルダで）:
    実機:        powershell -NoProfile -ExecutionPolicy Bypass -File .\plow_gps.ps1 -Port COM5
    ダミーで確認: powershell -NoProfile -ExecutionPolicy Bypass -File .\plow_gps.ps1 -InputFile .\plow_gps_sample.txt
  （-ExecutionPolicy Bypass は、この1回だけ、スクリプトの実行を許す指定。PC全体の設定は、変えない。
    すでに実行できる設定のPCなら、不要。）
  使えるポート（COM番号）を知りたいとき: -Port を付けずに実行すると、一覧を出す。
  止めるときは Ctrl+C。

  やること:
    Spresense（gnss_line.ino）が出す行 "GPS,<fix>,<numSat>,<緯度>,<経度>" を読み、
    fix が 1 のときだけ、POST /api/v1/plow-position に {id, lat, lon, source:"gps"} を送る。
    画面には、「デモ用: 手元のSpresenseを、除雪車の代わりに使っています」と出る（source="gps"）。

  位置の扱い:
    - 緯度・経度は、画面にも、ファイルにも、出さない（出すのは、Fixの有無、衛星の数、送った回数だけ）。
    - 送り先は、この PC の server.py（localhost / 127.0.0.1）だけ。
    - Arduino IDE のシリアルモニタは、閉じておく（同じポートを、同時には使えない）。
#>
param(
  [string]$Port = "",
  [string]$InputFile = "",
  [string]$Id = "spresense",
  [int]$Baud = 115200,
  [string]$Url = "http://127.0.0.1:8000/api/v1/plow-position"
)

$ErrorActionPreference = "Stop"

if ($Url -notmatch '^http://(localhost|127\.0\.0\.1):[0-9]+/') {
  Write-Host "送り先は、この PC の server.py（localhost）だけにしています。"
  exit 1
}
if ($Id -notmatch '^[A-Za-z0-9_-]{1,32}$') {
  Write-Host "-Id は、英数字と - _ だけ、32文字までです。"
  exit 1
}

$inv = [System.Globalization.CultureInfo]::InvariantCulture
$script:sent = 0
$script:lastState = ""
$script:lastPrint = [DateTime]::MinValue
$script:lastErr = [DateTime]::MinValue

# 1行を読む。形が合わない行（# の行や、壊れた行）は、$null を返す。
function ConvertFrom-GpsLine([string]$line) {
  $m = [regex]::Match($line.Trim(), '^GPS,([01]),([0-9]+),(-?[0-9]+(?:\.[0-9]+)?)?,(-?[0-9]+(?:\.[0-9]+)?)?$')
  if (-not $m.Success) { return $null }
  $o = [pscustomobject]@{
    Fix    = ($m.Groups[1].Value -eq "1")
    NumSat = [int]$m.Groups[2].Value
    Lat    = $null
    Lon    = $null
    Bad    = $false
  }
  if ($o.Fix) {
    if ($m.Groups[3].Value -eq "" -or $m.Groups[4].Value -eq "") { $o.Bad = $true; return $o }
    $lat = [double]::Parse($m.Groups[3].Value, $inv)
    $lon = [double]::Parse($m.Groups[4].Value, $inv)
    if ($lat -lt -90 -or $lat -gt 90 -or $lon -lt -180 -or $lon -gt 180) { $o.Bad = $true; return $o }
    $o.Lat = $lat
    $o.Lon = $lon
  }
  return $o
}

function Send-Position([double]$lat, [double]$lon) {
  $body = ([ordered]@{ id = $Id; lat = $lat; lon = $lon; source = "gps" } | ConvertTo-Json -Compress)
  Invoke-RestMethod -Uri $Url -Method Post -ContentType "application/json" -Body $body -TimeoutSec 3 | Out-Null
}

# 状態が変わったとき、または5秒ごとに、1行だけ表示する（緯度・経度は、表示しない）。
function Show-State([string]$state, [bool]$force) {
  $now = Get-Date
  if ($force -or $state -ne $script:lastState -or ($now - $script:lastPrint).TotalSeconds -ge 5) {
    Write-Host ("[{0}] {1}" -f $now.ToString("HH:mm:ss"), $state)
    $script:lastState = $state
    $script:lastPrint = $now
  }
}

function Invoke-Line([string]$line) {
  $r = ConvertFrom-GpsLine $line
  if ($null -eq $r) { return }
  if ($r.Bad) {
    Show-State ("衛星 {0} | 位置の値が、おかしいので、読み飛ばしました" -f $r.NumSat) $false
    return
  }
  if (-not $r.Fix) {
    Show-State ("Fixなし（No-Fix） | 衛星 {0} | まだ送っていません" -f $r.NumSat) $false
    return
  }
  try {
    Send-Position $r.Lat $r.Lon
    $script:sent++
    Show-State ("Fixあり | 衛星 {0} | 送信 OK（累計 {1} 回）" -f $r.NumSat, $script:sent) $false
  } catch {
    $now = Get-Date
    if (($now - $script:lastErr).TotalSeconds -ge 10) {
      Write-Host "  送れませんでした（server.py は動いていますか？）"
      $script:lastErr = $now
    }
  }
}

Write-Host "Spresense の位置を、アプリに送ります（送り先: $Url ）。止めるときは Ctrl+C。"
Write-Host "画面には、緯度・経度は出しません。"

if ($InputFile -ne "") {
  # 確認用: シリアルの代わりに、ファイルから読む
  foreach ($line in (Get-Content -Path $InputFile -Encoding UTF8)) {
    Invoke-Line $line
    Start-Sleep -Milliseconds 300
  }
  Show-State ("ファイルの最後まで、読みました（送信 {0} 回）" -f $script:sent) $true
  exit 0
}

if ($Port -eq "") {
  $names = [System.IO.Ports.SerialPort]::GetPortNames()
  if ($names.Count -eq 0) {
    Write-Host "使えるシリアルポートが、見つかりません。USBケーブルで、ボードをつないでください。"
  } else {
    Write-Host ("使えるポート: " + ($names -join ", "))
    Write-Host "-Port COM○ を付けて、もう一度、実行してください（Arduino IDEの「ツール→ポート」と、同じ番号）。"
  }
  exit 1
}

$sp = New-Object System.IO.Ports.SerialPort($Port, $Baud, [System.IO.Ports.Parity]::None, 8, [System.IO.Ports.StopBits]::One)
$sp.ReadTimeout = 3000
$sp.NewLine = "`n"
try {
  $sp.Open()
  while ($true) {
    try {
      $line = $sp.ReadLine()
    } catch [System.TimeoutException] {
      Show-State "ボードから、データが来ません（3秒）。USBと、書き込んだプログラムを、確かめてください" $false
      continue
    }
    Invoke-Line $line
  }
} finally {
  if ($sp.IsOpen) { $sp.Close() }
}
