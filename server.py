"""積雪時の危険度プラットフォームのデモ。PC上で、小さなサーバーを動かす。

使い方（実装フォルダで）:
  python server.py
  → ブラウザで http://localhost:8000/ を開く（自動で開く）

画面（チームの決定 2026-11-11。初期画面は「危なさマップ」）:
  一般客 … 危なさマップ（無料）。観測所の積雪から、仮に換算した危険度を、地図に出す。
  企業   … 運送会社向けのナビ（有料の想定）。出発地・目的地を選び、危険度が低い道を比べる。
  自治体 … 危なさマップ（無料）＋ データをAPIで取得（無料・読み取りのみ）。

積雪データ:
  過去の日（富山県のみ。富山データ連携基盤） ／ いま（全国。気象庁アメダス）
  気象庁のデータは、観測値だけ（予報・警報は出さない）。積雪がない時期は、データなしになる。

API（自治体向け。デモなので、認証・回数制限は、まだ無い）:
  GET /api/v1/danger-points?source=toyama&date=2026-02-01&hour=0
  GET /api/v1/danger-points?source=jma

除雪車の位置（デモ。疑似データ、または実機のGPS。画面には、どちらかを必ず表示する）:
  POST /api/v1/plow-position   {"id":"plow-1","lat":36.7,"lon":137.2,"source":"sim"}（source は sim か gps）
  GET  /api/v1/plow-position   いまの位置と、「何秒前か」
  疑似データを送る: 別のターミナルで python plow_sim.py

止めるときは、ターミナルで Ctrl+C。
"""
import json
import os
import re
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import plow_position
import route_danger
import snow_data

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8000
lock = threading.Lock()  # 外部サーバーに負担をかけないため、通信を伴う計算は1つずつ
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PAGE = """<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SnowNow | 積雪路面リスク</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
:root{color-scheme:light;--ink:#172b4d;--muted:#66758b;--line:#e4eaf1;--blue:#1769aa;--ice:#eaf5fb}
*{box-sizing:border-box}
body{margin:0;font-family:"Yu Gothic UI","Meiryo",sans-serif;color:var(--ink);background:#dce8ed}
#map{height:100vh}
#map.pick{cursor:crosshair}
#map-brand{position:absolute;z-index:900;top:22px;left:80px;display:flex;align-items:center;gap:12px;
           padding:10px 16px 10px 10px;border:1px solid rgba(255,255,255,.8);border-radius:16px;
           background:rgba(255,255,255,.94);box-shadow:0 8px 28px rgba(22,47,70,.14);pointer-events:none}
#brand-mark{display:grid;place-items:center;width:42px;height:42px;border-radius:13px;background:#123d5a;color:#fff;
            font-size:15px;font-weight:800;letter-spacing:-1px}
#map-brand strong{display:block;font-size:15px;letter-spacing:.04em}
#map-brand span{display:block;margin-top:2px;color:var(--muted);font-size:11px}
#panel{position:fixed;z-index:1000;top:18px;right:18px;bottom:18px;width:390px;max-width:calc(100vw - 36px);
       padding:18px;overflow:auto;border:1px solid rgba(255,255,255,.85);border-radius:22px;
       background:rgba(255,255,255,.96);box-shadow:0 16px 48px rgba(24,49,71,.2);
       font-size:14px;line-height:1.55;backdrop-filter:blur(14px)}
#panel h3{margin:0 0 3px;font-size:21px;line-height:1.35;letter-spacing:-.03em}
#panel .eyebrow{display:block;margin-bottom:5px;color:var(--blue);font-size:10px;font-weight:800;letter-spacing:.14em}
#panel .intro{margin:0 0 16px;color:var(--muted);font-size:12px}
#tabs{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;margin:-18px -18px 17px;padding:12px 14px;
      border-bottom:1px solid var(--line);background:rgba(255,255,255,.97);position:sticky;top:-18px;z-index:2}
#tabs button{min-width:0;margin:0;padding:9px 5px;border:0;border-radius:10px;background:transparent;
             color:#637187;font-size:13px;font-weight:700;cursor:pointer}
#tabs button.on{background:#e8f3fa;color:#145d91;box-shadow:inset 0 0 0 1px #d4e8f5}
button,select,input{font:inherit}
button{padding:10px 13px;border:1px solid #d5e0e9;border-radius:10px;background:#fff;color:var(--ink);
       font-weight:700;cursor:pointer;transition:background .15s,border-color .15s,transform .15s}
button:hover:not(:disabled){border-color:#9bbbd1;background:#f4f9fc}
button:active:not(:disabled){transform:translateY(1px)}
button:disabled{cursor:not-allowed;opacity:.5}
select,input{max-width:100%;padding:8px 10px;border:1px solid #d5e0e9;border-radius:9px;background:#fff;color:var(--ink)}
select:focus,input:focus,button:focus-visible{outline:3px solid rgba(23,105,170,.2);outline-offset:1px}
.row{margin:9px 0}
.row select,.row input{margin-left:5px}
.row label{color:#53647a;font-size:12px;font-weight:700}
.section-label{margin:15px 0 6px;color:#53647a;font-size:11px;font-weight:800;letter-spacing:.08em}
.rec{color:#177344;font-weight:800}
.warn{color:#a9520b}
.small{font-size:11px;color:var(--muted)}
#guide{margin:9px 0 12px;padding:10px 12px;border-radius:10px;background:var(--ice);color:#34536b;font-weight:700}
#result,#pmsg{margin-top:12px}
.tag{display:inline-block;padding:2px 8px;border-radius:99px;background:#e9f2f8;color:#25658d;
     font-size:10px;font-weight:800;vertical-align:middle}
details summary{cursor:pointer;font-weight:700}
details.note,details.src{margin-top:9px}
.note,.src{padding:10px 12px;border:1px solid var(--line);border-radius:12px;background:#f8fafc;font-size:12px}
.note{background:#fff8ed;border-color:#f1dfbf}
.src{color:#53647a}
.note ul,.src ul{margin:7px 0 0;padding-left:1.2em}
.note li,.src li{margin-bottom:4px}
.legend{display:flex;align-items:center;gap:5px;color:#52647a;font-size:11px}
.legend span{display:inline-block;width:11px;height:11px;margin-right:2px;border-radius:50%}
#plowBox{margin-top:14px;padding:12px;border:1px solid #e4d8f1;border-radius:13px;background:#faf7fd;font-size:12px}
#plowBox> b{font-size:13px}
.plowdot{width:26px;height:26px;border-radius:50%;color:#fff;font-weight:bold;font-size:14px;text-align:center;line-height:26px;
         border:2px solid #fff;box-shadow:0 2px 8px rgba(0,0,0,.35)}
code{display:inline-block;margin:4px 0;padding:4px 7px;border-radius:7px;background:#f1f5f8;word-break:break-all;font-size:11px}
table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
td,th{padding:7px 6px;border-bottom:1px solid var(--line);text-align:right}
th:first-child,td:first-child{text-align:left}
a{color:var(--blue)}
[hidden]{display:none!important}
/* スマホでは地図を上、操作パネルを下に配置 */
@media (max-width:700px){
  body{display:flex;flex-direction:column;height:100vh;height:100dvh;overflow:hidden}
  #map{flex:1 1 auto;height:auto;min-height:0}
  #map-brand{top:12px;left:58px;padding:7px 11px 7px 7px;border-radius:13px}
  #brand-mark{width:36px;height:36px;border-radius:11px}
  #map-brand strong{font-size:13px}
  #map-brand span{font-size:10px}
  #panel{position:static;flex:0 0 auto;width:auto;max-width:none;max-height:49vh;max-height:49dvh;
         border:0;border-radius:20px 20px 0 0;padding:14px 16px calc(12px + env(safe-area-inset-bottom,0px))}
  #tabs{top:-14px;margin:-14px -16px 14px;padding:9px 12px}
  #panel h3{font-size:19px}
  button{font-size:15px;padding:10px 13px}
  #tabs button{font-size:13px;padding:9px 4px}
  select,input{font-size:16px}  /* 16px未満だと、iPhoneで入力時に画面が拡大される */
  #guide{font-size:14px}
}
</style></head><body>
<div id="map"></div>
<div id="map-brand" aria-label="SnowNow 積雪路面リスクマップ">
  <div id="brand-mark" aria-hidden="true">SN</div>
  <div><strong>SnowNow</strong><span>積雪路面リスクマップ</span></div>
</div>
<div id="panel">
  <div id="tabs">
    <button data-tab="public" class="on">一般客</button>
    <button data-tab="company">企業</button>
    <button data-tab="gov">自治体</button>
  </div>
  <h3><span class="eyebrow">SNOW RISK MONITOR</span>積雪路面リスク</h3>
  <p class="intro">観測データから地域の状況を確認できます</p>

  <div class="section-label">表示設定</div>
  <div class="row"><label for="region">地域</label><select id="region"></select></div>
  <div class="row"><label for="source">積雪データ</label><select id="source">
      <option value="toyama">過去の日（富山県のみ）</option>
      <option value="jma">いま（全国・気象庁）</option></select></div>
  <div class="row" id="dateRow"><label for="date">日時</label><input id="date" value="2026-02-01" size="10" aria-label="日付"> <input id="hour" value="0" size="2" aria-label="時刻">時</div>
  <div class="row warn small" id="regionWarn" hidden>この積雪データは、富山県だけです。ほかの地域では、観測所が遠く、あてになりません。</div>

  <section id="s-public">
    <div class="row">無料。観測所の積雪から、仮に換算した「危なさ」を、地図に出します（坂は含みません）。</div>
    <button id="loadP">危なさマップを更新</button>
    <div id="pmsg"></div>
    <div class="legend row"><span style="background:#2e9e44"></span>低い　<span style="background:#e6b800"></span>中　<span style="background:#d62728"></span>高い</div>
    <div class="small">道ごとの危険度（ルートの比較）は、「企業」タブで見られます。</div>
  </section>

  <section id="s-company" hidden>
    <div class="row">運送会社向けのナビ<span class="tag">有料の想定</span></div>
    <div id="guide">地図をクリックして、出発地を選んでください。</div>
    <button id="go" disabled>危険度を計算</button><button id="reset">選び直す</button>
    <div id="result"></div>
  </section>

  <section id="s-gov" hidden>
    <div class="row">無料。上の地図（危なさマップ）に加えて、同じデータを、APIで取得できます（読み取りのみ）。</div>
    <button id="loadG">地図を更新</button><button id="callApi">APIでデータを取得</button>
    <div class="row small">API のアドレス（いまの設定）:<br><code id="apiUrl"></code><br><a id="apiLink" href="#" target="_blank">JSONを開く</a></div>
    <div id="gmsg"></div>
    <div class="small">デモのため、利用登録・認証・回数制限は、まだありません。</div>
  </section>

  <div id="plowBox"><b>除雪車</b><span class="tag">デモ</span>
    <div id="plowMsg" class="small">位置は、まだ届いていません。（疑似データは、python plow_sim.py で送ります）</div></div>

  <details class="note" id="d1">
    <summary>注意</summary>
    <ul>
      <li>「危険度を計算」「更新」は、続けて何度も押さないでください。</li>
      <li>無料の地図サーバー（OSRM）は、1秒に1回までの決まりがあります。</li>
      <li>「危険度を計算」は、計算の後、5秒間は押せません。</li>
      <li>積雪データ: 「過去の日」は富山県のみ。「いま」は全国ですが、気象庁の観測所のうち、積雪を報告しているものだけです。積雪がない時期は、データなしになります（「安全」という意味では、ありません）。</li>
      <li>気象庁のデータは、観測値です。予報や警報では、ありません。</li>
      <li>数字は、試作の仮の値です。実際の危険さを表すものではありません。</li>
    </ul>
  </details>
  <details class="src" id="d2">
    <summary>出典</summary>
    <ul>
      <li>富山データ連携基盤（降積雪量データ）を加工して作成（CC BY 4.0）</li>
      <li>出典：気象庁ホームページ（アメダス）を加工して作成（公共データ利用規約 第1.0版）</li>
      <li>国土地理院（地理院タイル、標高API）</li>
      <li>道の候補: OSRM、<a href="https://www.openstreetmap.org/copyright" target="_blank">© OpenStreetMap contributors</a>（ODbL）</li>
    </ul>
  </details>
</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const REGIONS=[["富山県",36.695,137.211],["石川県",36.594,136.626],["福井県",36.065,136.222],["新潟県",37.902,139.023],
  ["長野県",36.651,138.181],["岐阜県",35.391,136.722],["北海道（札幌）",43.064,141.347],["青森県",40.824,140.740],
  ["岩手県",39.704,141.145],["秋田県",39.719,140.102],["山形県",38.240,140.364],["福島県",37.750,140.468]];
const $=id=>document.getElementById(id);
// minZoom:9 … 標準地図は、ズームレベル5〜8（日本全体が見える縮尺）では、出典のほかに、GEBCO・海上保安庁許可番号・VMAP0の
// 出所も書く決まり（地理院タイル一覧）。その表示をしなくて済むよう、9より縮小できなくした（2026-11-21）
const map = L.map('map',{fadeAnimation:false,zoomAnimation:false,markerZoomAnimation:false,minZoom:9}).setView([36.65, 137.25], 10);
L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png',
  {attribution:'<a href="https://maps.gsi.go.jp/development/ichiran.html">国土地理院</a>', maxZoom:18}).addTo(map);

// 注意・出典: PCでは最初から開く。スマホ（幅700px以下）では閉じて、タップで開く
const narrow=window.matchMedia('(max-width:700px)').matches;
['d1','d2'].forEach(id=>{ $(id).open=!narrow; });
// パネルの高さが変わると地図の大きさも変わるので、地図に知らせる
new ResizeObserver(()=>map.invalidateSize()).observe($('map'));

const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function color(d){ return d<40?'#2e9e44':d<70?'#e6b800':'#d62728'; }

// ---- 地域・積雪データの設定 ----
REGIONS.forEach((r,i)=>{ const o=document.createElement('option'); o.value=i; o.textContent=r[0]; $('region').appendChild(o); });
function params(){
  const q=new URLSearchParams({source:$('source').value});
  if($('source').value==='toyama'){ q.set('date',$('date').value); q.set('hour',$('hour').value); }
  return q;
}
function apiPath(){ return '/api/v1/danger-points?'+params(); }
function refreshSettings(){
  const toyama=$('source').value==='toyama';
  $('dateRow').hidden=!toyama;
  $('regionWarn').hidden=!(toyama && $('region').value!=='0');
  $('apiUrl').textContent=location.origin+apiPath();
  $('apiLink').href=apiPath();
}
$('region').onchange=()=>{ const r=REGIONS[$('region').value]; map.setView([r[1],r[2]],9); refreshSettings(); };
['source','date','hour'].forEach(id=>$(id).addEventListener('change',refreshSettings));
refreshSettings();

// ---- タブ ----
const stationLayer=L.layerGroup().addTo(map);   // 一般客・自治体: 観測所の点
const routeLayer=L.layerGroup();                // 企業: 出発地・目的地・ルート
let tab='public';
document.querySelectorAll('#tabs button').forEach(b=>b.onclick=()=>{
  tab=b.dataset.tab;
  document.querySelectorAll('#tabs button').forEach(x=>x.classList.toggle('on',x===b));
  $('s-public').hidden=tab!=='public'; $('s-company').hidden=tab!=='company'; $('s-gov').hidden=tab!=='gov';
  if(tab==='company'){ map.removeLayer(stationLayer); routeLayer.addTo(map); }
  else{ map.removeLayer(routeLayer); stationLayer.addTo(map); }
  $('map').classList.toggle('pick',tab==='company');
});

// ---- 一般客・自治体: 危なさマップ（観測所の点） ----
let lastLoad=0;
async function fetchPoints(){
  const r=await fetch(apiPath()); return r.json();
}
async function loadPoints(msgEl){
  if(Date.now()-lastLoad<5000){ msgEl.innerHTML='<span class="warn">続けて押さないでください（5秒あけてください）。</span>'; return null; }
  lastLoad=Date.now();
  msgEl.textContent='読み込み中です（初回は、30秒ほどかかることがあります）…';
  try{
    const d=await fetchPoints();
    if(d.error){ msgEl.innerHTML='<span class="warn">'+esc(d.error)+'</span>'; return null; }
    stationLayer.clearLayers();
    d.points.forEach(p=>{
      L.circleMarker([p.lat,p.lon],{radius:9,color:'#333',weight:1,fillColor:color(p.danger),fillOpacity:.85})
        .bindPopup('観測所 '+esc(p.id)+'<br>積雪深 '+p.snow_depth_cm+'cm<br>除雪度（仮） '+p.snow_score+'<br>危険度（積雪のみ・仮） '+p.danger)
        .addTo(stationLayer);
    });
    let clipped=false;   // 縮小の下限（9）のため、観測所の一部が画面の外になったか
    if(d.points.length){
      const b=L.featureGroup(stationLayer.getLayers()).getBounds();
      map.fitBounds(b,{padding:[30,30],maxZoom:11,animate:false});
      clipped=!map.getBounds().contains(b);
    }
    msgEl.innerHTML='観測所 '+d.count+' か所（'+esc(d.observed_at)+'）<div class="small">'+esc(d.attribution)+'</div>'
      +(clipped?'<div class="small warn">地図は、これ以上、縮小できません（国土地理院の地図の出典の決まりのため）。一部の観測所は、画面の外です。地図を動かすか、地域を選んでください。</div>':'');
    return d;
  }catch(e){ msgEl.innerHTML='<span class="warn">失敗しました: '+esc(e)+'</span>'; return null; }
}
$('loadP').onclick=()=>loadPoints($('pmsg'));
$('loadG').onclick=()=>loadPoints($('gmsg'));

// ---- 自治体: API ----
$('callApi').onclick=async()=>{
  const msg=$('gmsg'); msg.textContent='APIを呼んでいます…';
  try{
    const d=await fetchPoints();
    if(d.error){ msg.innerHTML='<span class="warn">'+esc(d.error)+'</span>'; return; }
    const top=d.points.slice().sort((a,b)=>b.danger-a.danger).slice(0,8);
    let h='取得できました: '+d.count+' 件（'+esc(d.observed_at)+'）<div class="small">'+esc(d.attribution)+'</div>'
      +'<table><tr><th>観測所</th><th>積雪深cm</th><th>危険度</th></tr>';
    top.forEach(p=>{ h+='<tr><td>'+esc(p.id)+'</td><td>'+p.snow_depth_cm+'</td><td>'+p.danger+'</td></tr>'; });
    msg.innerHTML=h+'</table><div class="small">危険度の高い順に、上位8件を表示。全件は「JSONを開く」。</div>';
  }catch(e){ msg.innerHTML='<span class="warn">失敗しました: '+esc(e)+'</span>'; }
};

// ---- 除雪車（デモ）: 位置を2秒ごとに読んで、地図に出す。全タブで見える ----
// 疑似データ（sim）と実機のGPS（gps）を、見分けられるように書く。古い位置は、「何秒前」と出す。
const plowLayer=L.layerGroup().addTo(map);
let plowSeen=false, plowBusy=false;
function plowNote(v){
  const who=v.source==='sim'?'疑似データ（作り物の動き）。実際の除雪車の位置では、ありません。'
    :'デモ用: 手元のSpresenseを、除雪車の代わりに使っています。行政の除雪車のデータでは、ありません。';
  const age=v.stale?'<span class="warn">最後の位置は '+Math.round(v.age_sec)+' 秒前です（古いので、いまの位置とは限りません）。</span>'
    :'最後の位置: '+Math.round(v.age_sec)+' 秒前。';
  return esc(v.id)+' … '+who+'<br>'+age;
}
async function pollPlow(){
  if(plowBusy) return; plowBusy=true;
  try{
    const r=await fetch('/api/v1/plow-position'); const d=await r.json();
    plowLayer.clearLayers();
    if(!d.vehicles.length){ $('plowMsg').textContent='位置は、まだ届いていません。（疑似データは、python plow_sim.py で送ります）'; return; }
    let html='';
    d.vehicles.forEach(v=>{
      const col=v.stale?'#888':(v.source==='sim'?'#7b1fa2':'#1565c0');
      if(v.trail.length>1) L.polyline(v.trail,{color:col,weight:3,opacity:.6,dashArray:'6 6'}).addTo(plowLayer);
      L.marker([v.lat,v.lon],{icon:L.divIcon({className:'',html:'<div class="plowdot" style="background:'+col+'">除</div>',iconSize:[26,26]}),zIndexOffset:1000})
        .bindTooltip(esc(v.id)+'（'+esc(v.source_label)+'）'+(v.stale?' 古い位置':'')).addTo(plowLayer);
      html+='<div>'+plowNote(v)+'</div>';
    });
    $('plowMsg').innerHTML=html;
    if(!plowSeen){ plowSeen=true; const v=d.vehicles[0]; if(!map.getBounds().contains([v.lat,v.lon])) map.setView([v.lat,v.lon],11,{animate:false}); }
  }catch(e){ $('plowMsg').innerHTML='<span class="warn">除雪車の位置を読めません（server.py が止まっていませんか）。地図の印は、最後に届いたものです。</span>'; }
  finally{ plowBusy=false; }
}
pollPlow(); setInterval(pollPlow,2000);

// ---- 企業: ナビ（ルートの危険度を比べる） ----
let origin=null, dest=null, mO=null, mD=null, lines=L.featureGroup().addTo(routeLayer);
const guide=$('guide'), go=$('go'), result=$('result');
map.on('click', e=>{
  if(tab!=='company') return;
  if(!origin){ origin=e.latlng; mO=L.marker(origin).addTo(routeLayer).bindTooltip('出発地',{permanent:true}); guide.textContent='次に、目的地を選んでください。'; }
  else if(!dest){ dest=e.latlng; mD=L.marker(dest).addTo(routeLayer).bindTooltip('目的地',{permanent:true}); guide.textContent='「危険度を計算」を押してください。'; go.disabled=false; }
});
$('reset').onclick=()=>{
  [mO,mD].forEach(m=>m&&routeLayer.removeLayer(m)); lines.clearLayers(); origin=dest=mO=mD=null;
  go.disabled=true; result.innerHTML=''; guide.textContent='地図をクリックして、出発地を選んでください。';
};
go.onclick=async()=>{
  go.disabled=true; lines.clearLayers();
  result.innerHTML='計算中です（30秒ほどかかることがあります）…';
  const q=params(); q.set('from',origin.lng+','+origin.lat); q.set('to',dest.lng+','+dest.lat);
  try{
    const r=await fetch('/route?'+q); const d=await r.json();
    if(d.error){ result.innerHTML='<span class="warn">'+esc(d.error)+'</span>'; go.disabled=false; return; }
    let html='';
    d.routes.forEach((rt,i)=>{
      rt.segments.forEach(s=>{
        L.polyline([[s.lat1+i*0.0004,s.lon1],[s.lat2+i*0.0004,s.lon2]],
          {color:color(s.danger),weight:rt.recommended?7:4,opacity:rt.recommended?1:0.6})
          .bindTooltip(rt.name+' / '+s.dist_m+'m / 勾配 '+s.grade_pct+'% / 危険度 '+s.danger).addTo(lines);
      });
      html+='<div class="'+(rt.recommended?'rec':'')+'"><b>'+rt.name+'</b>'+(rt.recommended?'（おすすめ）':'')+
        '<br>距離 '+rt.distance_km+'km / '+rt.duration_min+'分<br>危険度 平均 '+rt.danger_avg+'、最大 '+rt.danger_max+
        '、最大勾配 '+rt.max_grade_pct+'%</div><br>';
    });
    if(d.max_station_km>10) html+='<div class="warn">注意: 積雪の観測所が最大 '+d.max_station_km+'km 離れています。'+
      (d.source==='toyama'?'富山県の外では、結果があてになりません。':'観測所が遠いと、結果があてになりません。')+'</div><br>';
    html+='<div class="legend"><span style="background:#2e9e44"></span>低い　<span style="background:#e6b800"></span>中　<span style="background:#d62728"></span>高い</div>';
    if(d.attribution) html+='<div class="small">積雪データ: '+esc(d.observed_at)+'（'+esc(d.attribution)+'）</div>';
    result.innerHTML=html;
    guide.textContent='計算できました。';
    map.fitBounds(lines.getBounds(),{animate:false});
  }catch(e){ result.innerHTML='<span class="warn">失敗しました: '+esc(e)+'</span>'; }
  setTimeout(()=>{ go.disabled=false; }, 5000);   // 連打を防ぐ（5秒）
};
</script></body></html>
"""


def _check_params(q):
    """date と hour を確かめる（形がおかしいものは、エラー）。"""
    source = q.get("source", ["toyama"])[0]
    if source not in ("toyama", "jma"):
        raise ValueError("source は toyama か jma です")
    date = q.get("date", ["2026-02-01"])[0]
    if not DATE_RE.match(date):
        raise ValueError("date は 2026-02-01 の形で書いてください")
    hour = int(q.get("hour", ["0"])[0])
    if not 0 <= hour <= 23:
        raise ValueError("hour は 0〜23 です")
    return source, date, hour


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/route":
            try:
                source, date, hour = _check_params(q)
                o = [float(x) for x in q["from"][0].split(",")]
                d = [float(x) for x in q["to"][0].split(",")]
                with lock:
                    res = route_danger.analyze(o, d, date, hour, source=source)
                    route_danger.save_to_db(res["routes"], o, d, date, hour)
                return self._json(res)
            except Exception as e:  # 画面に、理由を出す
                return self._json({"error": "計算できませんでした: %s" % e})
        if u.path == "/api/v1/danger-points":
            # 自治体向けAPI（読み取りのみ）。観測所ごとの積雪深・除雪度（仮）・危険度（積雪のみ。仮）
            try:
                source, date, hour = _check_params(q)
                with lock:
                    snow = snow_data.get_snow(source, date, hour)
                pts = snow_data.danger_points(snow["stations"])
                return self._json({"source": source, "observed_at": snow["observed_at"],
                                   "attribution": snow["attribution"], "count": len(pts), "points": pts})
            except Exception as e:
                return self._json({"error": "取得できませんでした: %s" % e})
        if u.path == "/api/v1/plow-position":
            return self._json(plow_position.snapshot())
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        """除雪車の位置を受け取る（plow_sim.py や、後で実機のGPSが送る）。この PC の中だけ（127.0.0.1）。"""
        u = urllib.parse.urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = -1
        # 断る場合も、送られてきた分は、先に読み捨てる（読まずに答えると、相手に「接続が切れた」と見える）
        body = self.rfile.read(n) if 0 < n <= 65536 else b""
        if u.path != "/api/v1/plow-position":
            return self._send(404, "not found", "text/plain")
        try:
            # 他のサイトのページから、勝手に送られないよう、JSONの宣言があるものだけ受ける
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                raise ValueError("Content-Type は application/json にしてください")
            if not 0 < n <= 1024:
                raise ValueError("送るデータの大きさが、おかしいです")
            res = plow_position.update(json.loads(body.decode("utf-8")))
            return self._json({"ok": True, **res})
        except (ValueError, UnicodeDecodeError) as e:   # json の形の誤りも ValueError
            return self._json({"error": "受け取れませんでした: %s" % e}, 400)

    def log_message(self, fmt, *args):
        msg = fmt % args
        if "plow-position" in msg:   # 2秒ごとに来るので、ログに出さない（他のログが読みにくくなる）
            return
        print("  ", msg)


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("起動しました: http://localhost:%d/  （止めるときは Ctrl+C）" % PORT)
    threading.Timer(1.0, lambda: webbrowser.open("http://localhost:%d/" % PORT)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n停止しました")
