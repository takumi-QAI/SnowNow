// kintone に追加する1レコードの JSON を作る（項目は、docs/送信データ設計書.xlsx と同じ）。
// Arduino の機能を使っていないので、PC の上でも試験できる（tests/test_device_logic.py）。
#pragma once

#include <stdio.h>
#include <string.h>

// 端末ID・アプリの番号に使える文字か（英数字と - _ だけ。1〜32文字）。JSON を壊す文字を、入れないため
inline bool isSafeId(const char *text) {
  size_t n = strlen(text);
  if (n == 0 || n > 32) return false;
  for (size_t i = 0; i < n; i++) {
    char c = text[i];
    bool ok = (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '-' || c == '_';
    if (!ok) return false;
  }
  return true;
}

// buf に JSON を書く。入り切らない・ID がおかしいときは false。
//   measuredAt: 測った日時（例 2026-12-02T15:10:20+09:00）
inline bool buildKintoneRecord(char *buf, size_t size, const char *appId, const char *deviceId,
                               double lat, double lon, int numSat, const char *measuredAt) {
  if (!isSafeId(appId) || !isSafeId(deviceId) || strlen(measuredAt) != 25) return false;
  int n = snprintf(buf, size,
                   "{\"app\":\"%s\",\"record\":{"
                   "\"device_id\":{\"value\":\"%s\"},"
                   "\"lat\":{\"value\":\"%.6f\"},"
                   "\"lon\":{\"value\":\"%.6f\"},"
                   "\"num_sat\":{\"value\":\"%d\"},"
                   "\"measured_at\":{\"value\":\"%s\"}}}",
                   appId, deviceId, lat, lon, numSat, measuredAt);
  return n > 0 && (size_t)n < size;
}
