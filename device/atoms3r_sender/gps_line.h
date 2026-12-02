// Spresense（gnss_line.ino）が出す1行 "GPS,<fix>,<衛星の数>,<緯度>,<経度>" を読む。
// Arduino の機能を使っていないので、PC の上でも試験できる（tests/test_device_logic.py）。
#pragma once

#include <stdlib.h>
#include <string.h>

struct GpsLine {
  bool ok;        // 使える行か（形が違う行・値がおかしい行は false）
  bool fix;       // 位置が決まっているか（false のとき、lat・lon は使わない）
  int numSat;     // 見えている衛星の数
  double lat;     // 緯度（度）
  double lon;     // 経度（度）
};

// 数字だけの文字列か（1〜maxLen 文字）
inline bool isDigits(const char *text, size_t maxLen) {
  size_t n = strlen(text);
  if (n == 0 || n > maxLen) return false;
  for (size_t i = 0; i < n; i++) {
    if (text[i] < '0' || text[i] > '9') return false;
  }
  return true;
}

// 小数の文字列か（例 36.695300、-1.5）。指数（1e5）や、空は、認めない
inline bool isDecimal(const char *text) {
  if (*text == '-') text++;
  const char *dot = strchr(text, '.');
  if (dot == NULL) return isDigits(text, 3);
  char whole[8];
  size_t n = (size_t)(dot - text);
  if (n == 0 || n >= sizeof(whole)) return false;
  memcpy(whole, text, n);
  whole[n] = '\0';
  return isDigits(whole, 3) && isDigits(dot + 1, 9);
}

// 1行を読む。前後の空白と改行は、あってもよい。
inline GpsLine parseGpsLine(const char *line) {
  GpsLine result = {false, false, 0, 0.0, 0.0};

  char text[96];
  while (*line == ' ' || *line == '\t') line++;
  size_t n = strlen(line);
  while (n > 0 && (line[n - 1] == '\r' || line[n - 1] == '\n' || line[n - 1] == ' ')) n--;
  if (n >= sizeof(text)) return result;
  memcpy(text, line, n);
  text[n] = '\0';

  // カンマで、5つに分ける: "GPS", fix, 衛星の数, 緯度, 経度
  char *field[5];
  int count = 0;
  field[count++] = text;
  for (char *p = text; *p != '\0'; p++) {
    if (*p != ',') continue;
    if (count == 5) return result;   // カンマが多すぎる
    *p = '\0';
    field[count++] = p + 1;
  }
  if (count != 5 || strcmp(field[0], "GPS") != 0) return result;
  if (strcmp(field[1], "0") != 0 && strcmp(field[1], "1") != 0) return result;
  if (!isDigits(field[2], 3)) return result;

  result.numSat = atoi(field[2]);
  if (strcmp(field[1], "0") == 0) {   // Fixなし: 緯度・経度は、空のはず
    result.ok = (field[3][0] == '\0' && field[4][0] == '\0');
    return result;
  }
  if (!isDecimal(field[3]) || !isDecimal(field[4])) return result;
  double lat = strtod(field[3], NULL);
  double lon = strtod(field[4], NULL);
  if (lat < -90.0 || lat > 90.0 || lon < -180.0 || lon > 180.0) return result;

  result.ok = true;
  result.fix = true;
  result.lat = lat;
  result.lon = lon;
  return result;
}
