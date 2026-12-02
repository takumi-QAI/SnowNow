/*
  gnss_line.ino - Spresense（メインボードの内蔵GNSS）の位置を、USBシリアルに、1行で出す（段階③）
  （2026-12-02 書き直し。Sony の gnss.ino サンプルをもとにしている）

  出力（115200 bps）。PC側の plow_gps.ps1 が、この形を読む:
    GPS,<fix>,<numSat>,<緯度>,<経度>
      fix    : 1 = Fixあり、0 = Fixなし
      numSat : 見えている衛星の数
      緯度・経度 : fix が 1 のときだけ、小数6桁。fix が 0 のときは、空（GPS,0,3,, の形）
    "# " で始まる行は、説明の行（PC側は読み飛ばす）。

  ボードのLED:
    LED0 : 動いている印（更新のたびに、点滅）
    LED1 : Fixがあるとき、点灯
    LED3 : エラー（Gnss.begin などに失敗）

  注意:
    - 緯度・経度は、Fixのときだけ、シリアルに出る。自宅では使わない（大学で）。
    - 屋内では、Fixが出ないことが多い。窓際・屋外で、数分かかる。
    - Arduino IDE のシリアルモニタと、plow_gps.ps1 は、同時には使えない（同じポート）。
*/

#include <GNSS.h>

static SpGnss Gnss;

void setup() {
  Serial.begin(115200);
  sleep(3);  // USBがつながるまで、少し待つ

  // 起動中は、すべてのLEDを点ける
  ledOn(PIN_LED0);
  ledOn(PIN_LED1);
  ledOn(PIN_LED2);
  ledOn(PIN_LED3);

  int result = Gnss.begin();
  if (result != 0) {
    Serial.println("# Gnss begin error!!");
    ledOff(PIN_LED0);
    ledOff(PIN_LED1);
    ledOff(PIN_LED2);
    ledOn(PIN_LED3);
    exit(0);
  }

  // 使う衛星: GPS のみ（Sony のサンプルの初期値と同じ）
  Gnss.select(GPS);
  // Gnss.select(QZ_L1CA);  // みちびきも使うときは、この行の // を外す

  result = Gnss.start(COLD_START);
  if (result != 0) {
    Serial.println("# Gnss start error!!");
    ledOff(PIN_LED0);
    ledOff(PIN_LED1);
    ledOff(PIN_LED2);
    ledOn(PIN_LED3);
    exit(0);
  }

  Serial.println("# Gnss setup OK");
  ledOff(PIN_LED0);
  ledOff(PIN_LED1);
  ledOff(PIN_LED2);
  ledOff(PIN_LED3);
}

void loop() {
  static int heartbeat = 0;

  // 位置の更新を待つ（-1 = 来るまで待つ。ふつうは、1秒に1回）
  if (Gnss.waitUpdate(-1)) {
    SpNavData navData;
    Gnss.getNavData(&navData);

    // 動いている印（LED0）
    heartbeat = !heartbeat;
    if (heartbeat) {
      ledOn(PIN_LED0);
    } else {
      ledOff(PIN_LED0);
    }

    bool fix = (navData.posDataExist != 0) && (navData.posFixMode != FixInvalid);

    if (fix) {
      ledOn(PIN_LED1);
      Serial.print("GPS,1,");
      Serial.print((int)navData.numSatellites);
      Serial.print(",");
      Serial.print(navData.latitude, 6);
      Serial.print(",");
      Serial.println(navData.longitude, 6);
    } else {
      ledOff(PIN_LED1);
      Serial.print("GPS,0,");
      Serial.print((int)navData.numSatellites);
      Serial.println(",,");
    }
  } else {
    Serial.println("# data not update");
  }
}
