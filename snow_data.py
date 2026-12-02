"""積雪データの取得先を切り替える（富山県＝過去の日／気象庁アメダス＝いま・全国）。

どちらも、「観測所ごとの積雪深（cm）」を、同じ形（lon, lat, 積雪深cm, 観測所ID）で返す。

  toyama  富山データ連携基盤（CC BY 4.0）。5分ごと。過去の日を指定できる。富山県だけ。
  jma     気象庁アメダス（公共データ利用規約1.0）。「いま」だけ。全国。過去の日は取れない。

守っていること（規約原文は 規約原文/ にある。Claudeは弁護士ではないので、法的な最終判断ではない）:
  - 出典を表示する。加工したことも書く（attribution を、画面とAPIに付ける）。
  - 気象庁のサーバーに負担をかけない: 同じ結果を10分間は使い回す（通信は、10分に最大2回）。
  - 観測値だけを扱う。予報や警報は出さない（気象業務法17条・23条）。

【未確認】気象庁の積雪深（"snow"）の読み取りは、積雪のない今（2026-11-11）は、実データで確かめられない。
         積雪の季節になったら、必ず、実データで確認する（実装メモ.md）。
"""
import csv
import io
import json
import threading
import time
import urllib.request

UA = {"User-Agent": "team-study-route-danger/1.0"}

JMA_BASE = "https://www.jma.go.jp/bosai/amedas/"
JMA_CACHE_SEC = 600   # 気象庁のサーバーに負担をかけない。10分間は、同じ結果を使う
TOYAMA_PKG = "toyama16000-nttdata-snowfall-post-public"

ATTRIBUTION = {
    "toyama": "富山データ連携基盤（降積雪量データ）を加工して作成（CC BY 4.0）",
    "jma": "出典：気象庁ホームページ（アメダス）を加工して作成（公共データ利用規約 第1.0版）。観測値であり、予報・警報ではない",
}
SOURCE_LABEL = {"toyama": "過去の日（富山県のみ）", "jma": "いま（全国・気象庁アメダス）"}


def http_get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def snow_score_from_depth(depth_cm):
    """積雪深（cm）から、除雪度（0〜100）に、仮に換算。0cm→100、50cm以上→0。"""
    return max(0.0, min(100.0, 100.0 - depth_cm * 2.0))


# ---------- 富山県（過去の日） ----------
_toyama_cache = {}


def load_toyama(date, hour):
    """富山県の降積雪量データ（その日のCSV）から、指定時刻の、観測所ごとの積雪深を取る。"""
    key = (date, hour)
    if key in _toyama_cache:
        return _toyama_cache[key]
    d = json.loads(http_get("https://ckan.tdcp.pref.toyama.jp/api/3/action/package_show?id=" + TOYAMA_PKG, 30)
                   .decode("utf-8"))
    name = "nttdata-snowfall-post_%s.csv" % date
    res = [r for r in d["result"]["resources"] if r["name"] == name]
    if not res:
        raise RuntimeError("その日のデータがありません: " + name)
    raw = http_get(res[0]["url"], 120).decode("utf-8-sig")
    ts = "%s %02d:00:00" % (date, hour)
    stations = []
    for row in csv.DictReader(io.StringIO(raw)):
        if row["ts"] != ts or row["deficiency_flag"] not in ("0", ""):
            continue
        try:
            stations.append((float(row["lon"]), float(row["lat"]), float(row["snow_depth"]), row["id"]))
        except ValueError:
            pass
    if not stations:
        raise RuntimeError("その時刻のデータがありません: " + ts)
    _toyama_cache[key] = stations
    return stations


# ---------- 気象庁アメダス（いま・全国） ----------
def parse_amedas(table, data):
    """アメダスの観測所表と、ある時刻の観測値から、積雪深がある観測所だけを取り出す。

    table: amedastable.json の中身 {観測所ID: {"lat":[度,分], "lon":[度,分], ...}}
    data : その時刻の map/*.json の中身 {観測所ID: {"snow":[値, 品質], ...}}
    積雪深（"snow"、cm）が無い・品質が正常（0）でない観測所は、使わない（0cmとは、みなさない）。
    """
    out = []
    for sid, v in data.items():
        s = v.get("snow")
        if not s or s[0] is None or (len(s) > 1 and s[1] != 0):
            continue
        t = table.get(sid)
        if not t:
            continue
        lat = t["lat"][0] + t["lat"][1] / 60.0
        lon = t["lon"][0] + t["lon"][1] / 60.0
        out.append((lon, lat, float(s[0]), sid))
    return out


_jma_lock = threading.Lock()
_jma_cache = {"fetched": 0.0, "observed_at": None, "stations": [], "table": None}


def load_jma_latest():
    """気象庁アメダスの、最新の積雪深。(観測所のリスト, 観測時刻) を返す。10分間は、通信しない。"""
    with _jma_lock:
        c = _jma_cache
        if c["observed_at"] and time.time() - c["fetched"] < JMA_CACHE_SEC:
            return c["stations"], c["observed_at"]
        latest = http_get(JMA_BASE + "data/latest_time.txt", 30).decode("utf-8").strip()  # 例: 2026-11-11T23:10:00+09:00
        stamp = "".join(ch for ch in latest[:19] if ch.isdigit())                         # 20261111231000
        if c["table"] is None:
            c["table"] = json.loads(http_get(JMA_BASE + "const/amedastable.json", 30).decode("utf-8"))
        data = json.loads(http_get(JMA_BASE + "data/map/%s.json" % stamp, 30).decode("utf-8"))
        c["stations"] = parse_amedas(c["table"], data)
        c["observed_at"] = latest
        c["fetched"] = time.time()
        return c["stations"], c["observed_at"]


# ---------- 切り替え ----------
def get_snow(source, date="2026-02-01", hour=0):
    """積雪データを返す: {"source","observed_at","attribution","stations"}。"""
    if source == "toyama":
        st = load_toyama(date, hour)
        observed = "%s %02d:00" % (date, hour)
    elif source == "jma":
        st, observed = load_jma_latest()
        if not st:
            raise RuntimeError("いま、積雪を報告している観測所が、ありません（気象庁アメダス）。"
                               "積雪がない時期は、データなしになります。「安全」という意味では、ありません")
    else:
        raise ValueError("source は toyama か jma です")
    return {"source": source, "observed_at": observed, "attribution": ATTRIBUTION[source], "stations": st}


def danger_points(stations):
    """観測所ごとの点（地図・API用）。danger は、坂を考えない、積雪だけの危険度（100−除雪度）。"""
    pts = []
    for lon, lat, depth, sid in stations:
        score = snow_score_from_depth(depth)
        pts.append({"id": sid, "lon": round(lon, 5), "lat": round(lat, 5), "snow_depth_cm": depth,
                    "snow_score": round(score, 1), "danger": round(100.0 - score, 1)})
    return pts
