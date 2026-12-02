"""SnowNow の Webサーバー（app.py）。積雪時の「いま」を、1つの画面にまとめる。

動かし方（SnowNow フォルダで）:
  python backend/app.py            → ブラウザで http://localhost:8000/ が開く
  python backend/app.py --host 0.0.0.0   → 同じWi-Fiのスマホからも見られる（http://このPCのIPアドレス:8000/）
  止めるときは、ターミナルで Ctrl+C。

データの流れ:
  Spresense（GPS）→ M5 AtomS3R ─Wi-Fi→ kintone ─(kintone REST API)─┐
  気象庁アメダス（いま・全国） ──────────────────────────────────┼→ app.py（取得・判定）→ index.html（画面）
  富山データ連携基盤（過去の日・富山県） ─────────────────────────┘

使う人と、画面（チームの案）:
  一般ユーザー（無料）            … 積雪安全マップ ＋ ナビ（出発地 → 目的地）
  除雪業者（無料。GPSを付けてもらう）… 除雪優先度マップ
  企業（1台ごとの料金。Pro・Max）  … ナビの上位版（経由地・除雪ずみの道・自動更新など。plans.py）

API（すべて GET。読み取りだけ）:
  /api/v1/snow           積雪安全マップ用。観測所ごとの積雪・危険度と、地域のまとめ・ランキング
  /api/v1/route          ナビ。道（ルート）の危険度。plan=free | pro | max で、できることが変わる
  /api/v1/plow-priority  除雪優先度マップ用。観測所ごとの除雪優先度（高い順）
  /api/v1/plows          除雪車の位置と、通った跡（kintone から）
  /api/v1/plans          料金プランごとの違い
  /api/v1/danger-points  データを使いたい人向け。観測所ごとの積雪・危険度（JSON）
  共通のパラメーター: source=jma（いま）| toyama（過去の日）, date=2026-02-01, hour=7, pref=富山県 | all
"""
import argparse
import json
import os
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import judge
import kintone_client
import plans
import plow
import priority
import route_danger
import snow_data

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def load_env(path):
    """.env（「名前=値」の行）を読む。OSの環境変数に同じ名前があれば、そちらを優先する。"""
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and not name.strip().startswith("#"):
                values[name.strip()] = value.strip().strip('"').strip("'")
    values.update({k: v for k, v in os.environ.items() if k.startswith("KINTONE_")})
    return values


# ======================== 設定欄 ========================
# 秘密の値（APIトークンなど）は、ここには書かない。SnowNow フォルダの .env に書く（.env.example が見本）。
# .env は Git に入らないので、このファイルは、このまま、生成AIや GitHub に渡してよい。
_ENV = load_env(ROOT / ".env")
KINTONE_BASE_URL = _ENV.get("KINTONE_BASE_URL", "https://YOUR_SUBDOMAIN.cybozu.com")
KINTONE_APP_ID = _ENV.get("KINTONE_APP_ID", "YOUR_APP_ID")
KINTONE_API_TOKEN = _ENV.get("KINTONE_API_TOKEN_VIEW", "YOUR_API_TOKEN")   # 「レコード閲覧」だけのトークン

HOST = "127.0.0.1"              # この PC の中だけ。スマホから見るときは --host 0.0.0.0
PORT = 8000
DEFAULT_SOURCE = "jma"          # 最初に出すデータ: jma = いま（全国）
DEFAULT_DATE, DEFAULT_HOUR = "2026-02-01", 7   # 「過去の日」を選んだときの、最初の日時（富山で大雪だった朝）
# ========================================================


def _kintone_records():
    return kintone_client.get_records(KINTONE_BASE_URL, KINTONE_APP_ID, KINTONE_API_TOKEN, plow.QUERY, plow.FIELDS)


# kintone が未設定（見本の値のまま）なら None。除雪車は「未設定」と画面に出る
PLOWS = (plow.PlowStore(_kintone_records)
         if kintone_client.is_configured(KINTONE_BASE_URL, KINTONE_APP_ID, KINTONE_API_TOKEN) else None)
_route_lock = threading.Lock()   # 道の計算は、外のサーバーに負担をかけないよう、1つずつ


# ---------- パラメーターの確認 ----------
def _one(q, name, default=None):
    return q.get(name, [default])[0]


def snow_params(q):
    """source・date・hour を確かめて返す。形がおかしければ ValueError。"""
    source = _one(q, "source", DEFAULT_SOURCE)
    if source not in snow_data.SOURCE_LABEL:
        raise ValueError("source は jma か toyama です")
    date = _one(q, "date", DEFAULT_DATE)
    try:
        datetime.strptime(date, "%Y-%m-%d")
        hour = int(_one(q, "hour", DEFAULT_HOUR))
    except ValueError:
        raise ValueError("date は 2026-02-01 の形、hour は 0〜23 の数字で書いてください") from None
    if not 0 <= hour <= 23:
        raise ValueError("hour は 0〜23 です")
    return source, date, hour


def stops_param(q):
    """stops=経度,緯度;経度,緯度;… を、[(経度, 緯度), ...] にする。"""
    try:
        stops = [tuple(float(v) for v in part.split(",")) for part in _one(q, "stops", "").split(";")]
    except ValueError:
        raise ValueError("stops は「経度,緯度;経度,緯度」の形で書いてください") from None
    if any(len(s) != 2 for s in stops):
        raise ValueError("stops は「経度,緯度;経度,緯度」の形で書いてください")
    return stops


def load_judged(q):
    """積雪データを取り、観測所ごとに判定を付ける。(データの説明, 判定ずみの観測所) を返す。"""
    snow = snow_data.get_snow(*snow_params(q))
    stations = judge.judge_stations(snow.pop("stations"))
    return snow, stations


def in_pref(stations, pref):
    return stations if pref == "all" else [s for s in stations if s["pref"] == pref]


def plow_points(snow):
    """除雪車の、直近の位置。kintone が未設定のとき・「過去の日」のデータのときは、使わない（空）。"""
    if PLOWS is None or snow["source"] != "jma":
        return []
    return PLOWS.recent_points()


# ---------- API ----------
def api_snow(q):
    """積雪安全マップ用: 全部の観測所（地図に出す）と、選んだ地域のまとめ・ランキング。"""
    snow, stations = load_judged(q)
    pref = _one(q, "pref", "all")
    selected = in_pref(stations, pref)
    regions = {}
    for s in stations:   # 観測所番号の順（北から南）に、都道府県を並べる
        r = regions.setdefault(s["pref"], {"name": s["pref"], "count": 0, "snowy": 0})
        r["count"] += 1
        r["snowy"] += s["snow_depth_cm"] > 0
    return {**snow, "pref": pref, "regions": list(regions.values()),
            "overview": judge.overview(selected), "ranking": judge.ranking(selected),
            "national_ranking": judge.ranking(stations, 5), "stations": stations}


def api_danger_points(q):
    """データを使いたい人向け: 観測所ごとの積雪・危険度（pref で、都道府県をしぼれる）。"""
    snow, stations = load_judged(q)
    points = in_pref(stations, _one(q, "pref", "all"))
    return {**snow, "count": len(points), "points": points}


def api_plows(q):
    """除雪車の位置と、通った跡。"""
    if PLOWS is None:
        return {"configured": False, "error": None, "vehicles": [],
                "message": "kintone の設定が、まだです（.env に書きます。README の「kintone の準備」を見てください）"}
    return PLOWS.snapshot()


def api_plow_priority(q):
    """除雪優先度マップ用: 選んだ地域の観測所を、除雪優先度の高い順に。"""
    snow, stations = load_judged(q)
    pref = _one(q, "pref", "all")
    ranked = priority.prioritize(in_pref(stations, pref), plow_points(snow), time.time())
    return {**snow, "pref": pref,
            "plows_used": PLOWS is not None and snow["source"] == "jma",   # 除雪車の位置を、計算に使ったか
            "plowed_count": sum(1 for s in ranked if s["plowed"]), "count": len(ranked), "points": ranked}


def api_route(q):
    """ナビ: 道（ルート）の危険度。プランで、できることが変わる。同時には、1つだけ計算する。"""
    plan = plans.get_plan(_one(q, "plan", plans.DEFAULT_PLAN))
    stops = stops_param(q)
    plans.check_stops(plan, stops)
    route_danger.check_stops(stops)
    if not _route_lock.acquire(blocking=False):
        raise RuntimeError("ほかの道を、計算しています。少し待ってから、もう一度、押してください")
    try:
        snow, stations = load_judged(q)
        points = plow_points(snow) if plan["plowed_roads"] else []
        result = route_danger.analyze(stops, stations, points, with_arrival=plan["arrival_notes"])
        return {**snow, "plan": plan["id"], **result}
    finally:
        _route_lock.release()


def api_plans(q):
    """料金プランごとの違い（画面が、これを読んで、プランの説明と制限を出す）。"""
    return {"default": plans.DEFAULT_PLAN, "plans": list(plans.PLANS.values())}


API = {
    "/api/v1/snow": api_snow,
    "/api/v1/route": api_route,
    "/api/v1/plow-priority": api_plow_priority,
    "/api/v1/plows": api_plows,
    "/api/v1/plans": api_plans,
    "/api/v1/danger-points": api_danger_points,
}


def call_api(func, q):
    """API を呼び、(HTTPの状態コード, 返すJSON) にする。失敗したら、理由を error に入れる。"""
    try:
        return 200, func(q)
    except ValueError as e:        # パラメーターの誤り
        return 400, {"error": str(e)}
    except RuntimeError as e:      # データが無い、など
        return 503, {"error": str(e)}
    except Exception as e:         # 外のサーバーに、つながらない、など
        return 502, {"error": "データを取れませんでした（%s）" % e}


# ---------- 画面のファイル ----------
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}


def static_file(url_path):
    """frontend フォルダの中のファイルを返す: (中身, 種類)。無い・フォルダの外・知らない種類なら None。"""
    target = (FRONTEND / (url_path.lstrip("/") or "index.html")).resolve()
    if FRONTEND not in target.parents or target.suffix not in STATIC_TYPES or not target.is_file():
        return None
    return target.read_bytes(), STATIC_TYPES[target.suffix]


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, data, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path in API:
            code, body = call_api(API[u.path], urllib.parse.parse_qs(u.query))
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            return self._send(code, data, "application/json; charset=utf-8")
        found = static_file(urllib.parse.unquote(u.path))
        if found:
            return self._send(200, *found)
        self._send(404, "not found".encode("utf-8"), "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        msg = fmt % args
        if "/api/v1/plows" not in msg:   # 数秒ごとに来るので、ログに出さない（他のログが読みにくくなる）
            print("  ", msg)


def main():
    ap = argparse.ArgumentParser(description="SnowNow の Webサーバー")
    ap.add_argument("--host", default=HOST, help="0.0.0.0 にすると、同じWi-Fiのスマホからも見られる")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-browser", action="store_true", help="ブラウザを、自動で開かない")
    args = ap.parse_args()

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    url = "http://localhost:%d/" % args.port
    print("起動しました: %s  （止めるときは Ctrl+C）" % url)
    print("除雪車（kintone）: %s" % ("設定あり" if PLOWS else "未設定（.env に書くと、表示されます）"))
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n停止しました")


if __name__ == "__main__":
    main()
