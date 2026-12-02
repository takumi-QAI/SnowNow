// M5 AtomS3R のスケッチのうち、Arduino を使わない部分（行を読む・JSON を作る）を、PC の上で動かす。
// tests/test_device_logic.py が、g++ でコンパイルして、結果を確かめる。
//
// 入力（標準入力）: Spresense が出す行（1行ずつ）
// 出力: 行ごとの読み取り結果 → JSON の例 → ルート証明書
#include <stdio.h>

#include "gps_line.h"
#include "kintone_record.h"
#include "kintone_root_ca.h"

int main() {
  char line[256];
  while (fgets(line, sizeof(line), stdin) != NULL) {
    GpsLine r = parseGpsLine(line);
    printf("LINE ok=%d fix=%d sat=%d lat=%.6f lon=%.6f\n", r.ok, r.fix, r.numSat, r.lat, r.lon);
  }

  char body[320];
  const char *when = "2026-12-02T15:10:20+09:00";
  bool built = buildKintoneRecord(body, sizeof(body), "12", "plow-1", 36.6953, 137.2136, 7, when);
  printf("JSON %s\n", built ? body : "(failed)");

  char tiny[16];
  printf("REJECT small_buffer=%d bad_device=%d bad_app=%d bad_time=%d\n",
         !buildKintoneRecord(tiny, sizeof(tiny), "12", "plow-1", 36.6953, 137.2136, 7, when),
         !buildKintoneRecord(body, sizeof(body), "12", "plow\"1", 36.6953, 137.2136, 7, when),
         !buildKintoneRecord(body, sizeof(body), "", "plow-1", 36.6953, 137.2136, 7, when),
         !buildKintoneRecord(body, sizeof(body), "12", "plow-1", 36.6953, 137.2136, 7, "2026-12-02"));

  printf("%s", KINTONE_ROOT_CA);
  return 0;
}
