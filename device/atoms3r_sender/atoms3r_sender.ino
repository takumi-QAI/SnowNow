/*
  atoms3r_sender.ino - Spresense から受け取った位置を、Wi-Fi で kintone に送る（M5 AtomS3R。送信の係）

  流れ:  Spresense（GPS。gnss_line.ino）--シリアルの線--> M5 AtomS3R（このスケッチ）--Wi-Fi--> kintone --> app.py --> 画面

  準備（Arduino IDE）:
    - ボード: M5AtomS3R（ボードマネージャで M5Stack を入れる）
    - ライブラリ: M5Unified と M5GFX（新しい版にする。AtomS3R には M5Unified 0.2.17 以上・M5GFX 0.2.22 以上が、すすめられている）
    - secrets.example.h をコピーして secrets.h を作り、Wi-Fi と kintone の値を書く（secrets.h は Git に入らない）

  配線（Spresense → M5 AtomS3R）:
    Spresense の D01（UART2 の TX） → G1（Grove の白い線）
    Spresense の GND               → GND（Grove の黒い線）
    ※ Grove の赤い線（5V）は、Spresense のピンに、つながない。
    ※ AtomS3R のピンは 3.3V。Spresense 側を 3.3V にする（くわしくは gnss_line.ino の説明）。5V を入れると、壊れる。

  やること:
    Spresense が1秒ごとに出す行 "GPS,<fix>,<衛星の数>,<緯度>,<経度>" を読み、
    Fix があるときの最新の位置を、20秒に1回、kintone に1レコード追加する。
    送る項目: device_id, lat, lon, num_sat, measured_at（AtomS3R の時計。インターネットの時計に合わせる）

  届かなかったとき:
    送れなかった位置は、ためずに捨てて、次の送信を待つ（古い位置より、最新の位置が大事なため）。
    画面（app.py）は、最後の位置が60秒より古いと、「古い位置」と表示する。

  本体の画面（英数字だけ）:
    WiFi OK / --     Wi-Fi に、つながっているか
    Fix 1 s07        位置が決まっているか（1 か 0）と、衛星の数
    Sent 12          kintone に送れた回数
    Last 200         最後の送信の結果（200 = 成功。520 など = kintone のエラー。マイナス = つながらない）
  緯度・経度と APIトークンは、画面にも、USBのログにも、出さない。
*/

#include <M5Unified.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <time.h>

#include "secrets.h"          // Wi-Fi と kintone の設定（secrets.example.h をコピーして作る）
#include "gps_line.h"         // Spresense の1行を読む
#include "kintone_record.h"   // kintone に送る JSON を作る
#include "kintone_root_ca.h"  // kintone の証明書を確かめる

// ======================== 設定欄 ========================
static const char *DEVICE_ID = "plow-1";               // 端末ID（除雪車ごとに変える。英数字と - _）
static const int SPRESENSE_RX_PIN = 1;                 // G1（Grove の白い線）に、Spresense の D01（TX）をつなぐ
static const int SPRESENSE_TX_PIN = 2;                 // G2（使わない。つながなくてよい）
static const unsigned long SERIAL_BAUD = 115200;       // gnss_line.ino と同じ速さ
static const unsigned long SEND_INTERVAL_MS = 20000;   // 20秒に1回、送る（kintone のAPIは、1日1万回まで）
static const unsigned long FIX_FRESH_MS = 5000;        // 受け取ってから、これより古い位置は、送らない
static const unsigned long WIFI_RETRY_MS = 10000;      // Wi-Fi が切れたら、10秒ごとに、つなぎ直す
static const uint16_t HTTP_TIMEOUT_MS = 10000;
// ========================================================

static const int NOT_SENT_YET = 0;      // まだ1回も、送っていない
static const int CLOCK_NOT_READY = -100; // 時計が、まだ合っていない（Wi-Fi に、つながった直後）
static const int RECORD_ERROR = -101;    // 送るデータを、作れなかった（設定の誤り）

static GpsLine latest = {false, false, 0, 0.0, 0.0};   // 最後に受け取った、使える行
static unsigned long latestMs = 0;                     // それを受け取った時刻
static bool everSent = false;
static unsigned long lastSendMs = 0;
static unsigned long lastWifiTryMs = 0;
static unsigned long sentCount = 0;
static int lastResult = NOT_SENT_YET;

// ---------- Spresense から、1行ずつ読む ----------
static void readSpresense() {
  static char line[96];
  static size_t length = 0;
  static bool tooLong = false;

  while (Serial1.available() > 0) {
    char c = (char)Serial1.read();
    if (c != '\n') {
      if (length < sizeof(line) - 1) {
        line[length++] = c;
      } else {
        tooLong = true;   // 長すぎる行は、壊れているので、捨てる
      }
      continue;
    }
    line[length] = '\0';
    if (!tooLong) {
      GpsLine parsed = parseGpsLine(line);
      if (parsed.ok) {
        latest = parsed;
        latestMs = millis();
      }
    }
    length = 0;
    tooLong = false;
  }
}

static bool hasFreshFix() {
  return latest.ok && latest.fix && (millis() - latestMs <= FIX_FRESH_MS);
}

// ---------- Wi-Fi と時計 ----------
static void keepWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  if (millis() - lastWifiTryMs < WIFI_RETRY_MS) return;
  lastWifiTryMs = millis();
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

// いまの日時を、"2026-12-02T15:10:20+09:00" の形で書く。時計が、まだ合っていなければ false。
static bool nowText(char *buf, size_t size) {
  struct tm now;
  if (!getLocalTime(&now, 50)) return false;
  return strftime(buf, size, "%Y-%m-%dT%H:%M:%S+09:00", &now) == 25;
}

// ---------- kintone に、1レコード追加する ----------
// 返す値: 200 = 成功。そのほかの正の数 = kintone のエラー。マイナス = つながらない・準備ができていない。
static int postPosition(const GpsLine &position) {
  char when[32];
  if (!nowText(when, sizeof(when))) return CLOCK_NOT_READY;

  char body[320];
  if (!buildKintoneRecord(body, sizeof(body), KINTONE_APP_ID, DEVICE_ID,
                          position.lat, position.lon, position.numSat, when)) {
    return RECORD_ERROR;
  }

  WiFiClientSecure client;
  client.setCACert(KINTONE_ROOT_CA);   // 相手が、本物の kintone かを、確かめる
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  if (!http.begin(client, String("https://") + KINTONE_HOST + "/k/v1/record.json")) return RECORD_ERROR;
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Cybozu-API-Token", KINTONE_API_TOKEN_ADD);
  int code = http.POST((uint8_t *)body, strlen(body));
  if (code != 200) {
    // kintone が返した説明（例: フィールドコードの違い）を、USBのログに出す。APIトークンは、含まれない
    Serial.printf("send failed: %d %s\n", code, code > 0 ? http.getString().substring(0, 200).c_str() : "");
  }
  http.end();
  return code;
}

// ---------- 本体の画面 ----------
static void showStatus() {
  static char shown[96] = "";
  char text[96];
  snprintf(text, sizeof(text), "SnowNow\nWiFi %s\nFix %d s%02d\nSent %lu\nLast %d",
           WiFi.status() == WL_CONNECTED ? "OK" : "--",
           hasFreshFix() ? 1 : 0, latest.numSat, sentCount, lastResult);
  if (strcmp(text, shown) == 0) return;   // 変わったときだけ、書き直す（ちらつかないように）
  strcpy(shown, text);
  M5.Display.fillScreen(TFT_BLACK);
  M5.Display.setCursor(0, 4);
  M5.Display.print(text);
}

// 設定が、見本の値（YOUR_...）のままなら、画面に出して、止まる
static void stopIfNotConfigured() {
  const char *values[] = {WIFI_SSID, WIFI_PASSWORD, KINTONE_HOST, KINTONE_APP_ID, KINTONE_API_TOKEN_ADD};
  bool ready = isSafeId(DEVICE_ID) && isSafeId(KINTONE_APP_ID);
  for (const char *value : values) {
    if (strstr(value, "YOUR_") != NULL) ready = false;
  }
  if (ready) return;
  M5.Display.print("Set\nsecrets.h");
  Serial.println("secrets.h is not set (see secrets.example.h)");
  while (true) {
    delay(1000);
  }
}

void setup() {
  auto config = M5.config();
  M5.begin(config);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(TFT_WHITE, TFT_BLACK);
  Serial.begin(115200);   // USB（確認用のログ）

  stopIfNotConfigured();

  Serial1.begin(SERIAL_BAUD, SERIAL_8N1, SPRESENSE_RX_PIN, SPRESENSE_TX_PIN);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWifiTryMs = millis();
  configTzTime("JST-9", "ntp.nict.jp", "pool.ntp.org");   // 時計を、日本の時刻に合わせる
}

void loop() {
  readSpresense();
  keepWifi();

  bool due = !everSent || (millis() - lastSendMs >= SEND_INTERVAL_MS);
  if (due && hasFreshFix() && WiFi.status() == WL_CONNECTED) {
    lastResult = postPosition(latest);
    if (lastResult != CLOCK_NOT_READY) {   // 時計が合うまでは、すぐに、もう一度ためす
      everSent = true;
      lastSendMs = millis();
    }
    if (lastResult == 200) sentCount++;
  }

  showStatus();
  delay(10);
}
