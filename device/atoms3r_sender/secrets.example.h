// Wi-Fi と kintone の設定の見本（M5 AtomS3R 用）。
//
// 使い方:
//   1. このファイルをコピーして、名前を「secrets.h」にする（同じフォルダに置く）。
//   2. YOUR_... の所を、本物の値に書きかえてから、AtomS3R に書き込む。
//
// 守ること:
//   - 本物の値は、secrets.h にだけ書く。secrets.h は、Git に入らない設定にしてある（.gitignore）。
//   - secrets.h は、GitHub にも、生成AIにも、渡さない。相談するときは、この見本を渡す。
#pragma once

// Wi-Fi（SSID とパスワードだけで入れるもの。大学の、ID を入れて入る Wi-Fi は、使えない。スマホのテザリングなど）
#define WIFI_SSID "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

// kintone の場所（https:// は、付けない）
#define KINTONE_HOST "YOUR_SUBDOMAIN.cybozu.com"

// kintone のアプリ「SnowNow 除雪車の位置」の番号（アプリのURLの /k/ の後ろの数字）
#define KINTONE_APP_ID "YOUR_APP_ID"

// APIトークン（「レコード追加」だけにチェックしたもの）
#define KINTONE_API_TOKEN_ADD "YOUR_API_TOKEN_ADD"
