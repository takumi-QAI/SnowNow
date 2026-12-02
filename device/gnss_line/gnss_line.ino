/*
  gnss_line.ino - Spresense（メインボードの内蔵GNSS）の位置を、1行ずつ出す（位置を測る係）
  （Sony の gnss.ino サンプルをもとにしている）

  流れ:  Spresense（このスケッチ）--シリアルの線--> M5 AtomS3R（atoms3r_sender）--Wi-Fi--> kintone

  出力（115200 bps）。同じ行を、2か所に出す:
    Serial2 … UART2。D01（TX）のピンから、M5 AtomS3R に渡す
    Serial  … USB。Arduino IDE のシリアルモニタで、確かめるため
  行の形:
    GPS,<fix>,<numSat>,<緯度>,<経度>
      fix    : 1 = Fixあり（位置が決まった）、0 = Fixなし
      numSat : 見えている衛星の数
      緯度・経度 : fix が 1 のときだけ、小数6桁。fix が 0 のときは、空（GPS,0,3,, の形）
    "# " で始まる行は、説明の行（AtomS3R 側は、読み飛ばす）。

  配線（Spresense → M5 AtomS3R）:
    D01（UART2 の TX） → AtomS3R の G1（Grove の白い線）
    GND                → AtomS3R の GND（Grove の黒い線）
    ※ Grove の赤い線（5V）は、Spresense のピンに、つながない。
    ※ 電圧に注意: AtomS3R のピンは 3.3V。Spresense のメインボードのピンは 1.8V なので、
       拡張ボードを使い、拡張ボードの電圧の切り替えを「3.3V」にする（5V にしない。AtomS3R が壊れる）。
       メインボードだけで使うときは、1.8V → 3.3V のレベル変換が要る。
       つなぐ前に、Spresense のハードウェアガイドで、ピンと電圧を、確かめること。

  ボードのLED:
    LED0 : 動いている印（更新のたびに、点滅）
    LED1 : Fixがあるとき、点灯
    LED3 : エラー（Gnss.begin などに失敗）

  注意:
    - 屋内では、Fixが出ないことが多い。窓際・屋外で、数分かかる。
    - 緯度・経度は、Fixのときだけ、出る。自宅では使わない（大学で）。
*/

#include <GNSS.h>

static SpGnss Gnss;

// 位置の1行を出す（out は、Serial か Serial2）
static void printPosition(Print &out, bool fix, int numSat, double latitude, double longitude) {
  out.print("GPS,");
  out.print(fix ? 1 : 0);
  out.print(",");
  out.print(numSat);
  out.print(",");
  if (fix) {
    out.print(latitude, 6);
    out.print(",");
    out.println(longitude, 6);
  } else {
    out.println(",");
  }
}

// エラーのとき: 説明を出し、LED3 だけを点けて、止まる
static void stopWithError(const char *message) {
  Serial.println(message);
  ledOff(PIN_LED0);
  ledOff(PIN_LED1);
  ledOff(PIN_LED2);
  ledOn(PIN_LED3);
  exit(0);
}

void setup() {
  Serial.begin(115200);   // USB（確認用）
  Serial2.begin(115200);  // UART2（D01 から、M5 AtomS3R へ）
  sleep(3);  // USBがつながるまで、少し待つ

  // 起動中は、すべてのLEDを点ける
  ledOn(PIN_LED0);
  ledOn(PIN_LED1);
  ledOn(PIN_LED2);
  ledOn(PIN_LED3);

  if (Gnss.begin() != 0) {
    stopWithError("# Gnss begin error!!");
  }

  // 使う衛星: GPS のみ（Sony のサンプルの初期値と同じ）
  Gnss.select(GPS);
  // Gnss.select(QZ_L1CA);  // みちびきも使うときは、この行の // を外す

  if (Gnss.start(COLD_START) != 0) {
    stopWithError("# Gnss start error!!");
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
  if (!Gnss.waitUpdate(-1)) {
    Serial.println("# data not update");
    return;
  }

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
  } else {
    ledOff(PIN_LED1);
  }

  printPosition(Serial2, fix, (int)navData.numSatellites, navData.latitude, navData.longitude);  // AtomS3R へ
  printPosition(Serial, fix, (int)navData.numSatellites, navData.latitude, navData.longitude);   // USB（確認用）
}
