"""積雪データを取りに行く（気象庁アメダス＝いま・全国 ／ 富山データ連携基盤＝過去の日・富山県）。

どちらの取得先も、観測所ごとに、同じ形（dict）で返す。値が無い項目は None（0 とは、みなさない）:
  {"id", "name", "pref", "lat", "lon", "alt_m",
   "snow_depth_cm", "snow1h_cm", "snow6h_cm", "snow24h_cm", "temp_c"}

  jma     気象庁アメダス（公共データ利用規約 第1.0版）。「いま」だけ。全国。
  toyama  富山データ連携基盤（CC BY 4.0）。1時間ごと。過去の日を指定できる。富山県だけ。

守っていること:
  - 出典を表示する。加工したことも書く（attribution を、画面とAPIに付ける）。
  - 相手のサーバーに負担をかけない: 気象庁は10分に1回だけ確かめる。同じ時刻のデータは取り直さない。
  - 観測値だけを扱う。予報や警報は出さない。
  - 観測していない・欠測の値は使わない（0cm とは、みなさない）。

気象庁のデータの形（2026-12-02 に実データで確認）:
  - 積雪（snow, snow1h, snow6h, snow12h, snow24h）は、正時（毎時00分）のファイルにだけ入っている。
    10分ごとのファイルには入っていないので、最新時刻を「正時」に切り下げて読む。
  - 値は [値, 品質フラグ]。品質フラグが 0（正常）のものだけ使う。
    積雪を測っていない観測所は snow1h などが [0, None] になっている（これは「0cm」ではない）。
"""
import csv
import io
import json
import threading
import time
import urllib.request
from datetime import datetime, timedelta

UA = {"User-Agent": "SnowNow-student-project/1.0"}

JMA_BASE = "https://www.jma.go.jp/bosai/amedas/"
JMA_CACHE_SEC = 600   # 気象庁に、最新時刻を確かめに行くのは、10分に1回まで
JMA_OK = 0            # 品質フラグ: 0 = 正常

TOYAMA_API = "https://ckan.tdcp.pref.toyama.jp/api/3/action/package_show?id="
TOYAMA_PKG = "toyama16000-nttdata-snowfall-post-public"
TOYAMA_LIST_CACHE_SEC = 3600
TOYAMA_DAYS_KEPT = 6  # 読み込んだ日のデータを、いくつまで覚えておくか

ATTRIBUTION = {
    "jma": "出典：気象庁ホームページ（アメダス）を加工して作成（公共データ利用規約 第1.0版）。観測値であり、予報・警報ではない",
    "toyama": "富山データ連携基盤（降積雪量データ）を加工して作成（CC BY 4.0）",
}
SOURCE_LABEL = {"jma": "いま（全国・気象庁アメダス）", "toyama": "過去の日（富山県・富山データ連携基盤）"}

# アメダスの観測所番号の先頭2桁 → 都道府県（2026-12-02 に、各県の県庁所在地の観測所で確認）
_PREF_BY_PREFIX = {
    "31": "青森県", "32": "秋田県", "33": "岩手県", "34": "宮城県", "35": "山形県", "36": "福島県",
    "40": "茨城県", "41": "栃木県", "42": "群馬県", "43": "埼玉県", "44": "東京都", "45": "千葉県",
    "46": "神奈川県", "48": "長野県", "49": "山梨県", "50": "静岡県", "51": "愛知県", "52": "岐阜県",
    "53": "三重県", "54": "新潟県", "55": "富山県", "56": "石川県", "57": "福井県", "60": "滋賀県",
    "61": "京都府", "62": "大阪府", "63": "兵庫県", "64": "奈良県", "65": "和歌山県", "66": "岡山県",
    "67": "広島県", "68": "島根県", "69": "鳥取県", "71": "徳島県", "72": "香川県", "73": "愛媛県",
    "74": "高知県", "81": "山口県", "82": "福岡県", "83": "大分県", "84": "長崎県", "85": "佐賀県",
    "86": "熊本県", "87": "宮崎県", "88": "鹿児島県",
}
_PREF_BY_PREFIX.update({"%02d" % n: "北海道" for n in range(11, 25)})
_PREF_BY_PREFIX.update({"%02d" % n: "沖縄県" for n in range(91, 95)})


def pref_of(station_id):
    """アメダスの観測所番号から、都道府県の名前。分からなければ「不明」。"""
    return _PREF_BY_PREFIX.get(str(station_id)[:2], "不明")


def http_get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------- 気象庁アメダス（いま・全国） ----------
def _ok_value(pair):
    """[値, 品質フラグ] から、正常な値だけを取り出す。それ以外は None。"""
    if not isinstance(pair, list) or len(pair) < 2 or pair[0] is None or pair[1] != JMA_OK:
        return None
    return float(pair[0])


def parse_amedas(table, data):
    """アメダスの観測所表と、ある正時の観測値から、積雪深がある観測所だけを取り出す。

    table: amedastable.json の中身 {観測所番号: {"lat":[度,分], "lon":[度,分], "alt":m, "kjName":名前}}
    data : その時刻の map/*.json の中身 {観測所番号: {"snow":[値,品質], "snow6h":[値,品質], "temp":[値,品質], ...}}
    積雪深（snow）が正常でない観測所は、使わない（0cm とは、みなさない）。
    """
    out = []
    for sid, v in data.items():
        depth = _ok_value(v.get("snow"))
        t = table.get(sid)
        if depth is None or not t:
            continue
        out.append({
            "id": sid,
            "name": t.get("kjName") or sid,
            "pref": pref_of(sid),
            "lat": round(t["lat"][0] + t["lat"][1] / 60.0, 5),
            "lon": round(t["lon"][0] + t["lon"][1] / 60.0, 5),
            "alt_m": t.get("alt"),
            "snow_depth_cm": depth,
            "snow1h_cm": _ok_value(v.get("snow1h")),
            "snow6h_cm": _ok_value(v.get("snow6h")),
            "snow24h_cm": _ok_value(v.get("snow24h")),
            "temp_c": _ok_value(v.get("temp")),
        })
    return out


def jma_hours(latest):
    """最新時刻（例 2026-12-02T14:50:00+09:00）から、読む正時を、新しい順に2つ返す。

    積雪は、正時のファイルにだけ入っている。正時ちょうどの直後は、まだ積雪が入っていない
    ことがあるので、1つ前の正時も候補にする。
    """
    t = datetime.fromisoformat(latest).replace(minute=0, second=0, microsecond=0)
    return [t, t - timedelta(hours=1)]


_jma_lock = threading.Lock()
_jma_cache = {"checked": 0.0, "stamp": None, "observed_at": None, "stations": None, "table": None}


def load_jma_latest():
    """気象庁アメダスの、最新の正時の積雪。(観測所のリスト, 観測時刻) を返す。"""
    with _jma_lock:
        c = _jma_cache
        if c["stations"] is not None and time.time() - c["checked"] < JMA_CACHE_SEC:
            return c["stations"], c["observed_at"]
        latest = http_get(JMA_BASE + "data/latest_time.txt", 30).decode("utf-8").strip()
        if c["table"] is None:
            c["table"] = json.loads(http_get(JMA_BASE + "const/amedastable.json", 30).decode("utf-8"))
        for hour in jma_hours(latest):
            stamp = hour.strftime("%Y%m%d%H%M%S")
            if stamp == c["stamp"]:          # 同じ時刻のデータは、取り直さない
                break
            data = json.loads(http_get(JMA_BASE + "data/map/%s.json" % stamp, 30).decode("utf-8"))
            if any("snow" in v for v in data.values()):
                c["stamp"] = stamp
                c["observed_at"] = hour.isoformat()
                c["stations"] = parse_amedas(c["table"], data)
                break
        else:
            raise RuntimeError("気象庁アメダスに、積雪のデータが、まだ出ていません。少し待ってから、更新してください")
        c["checked"] = time.time()
        return c["stations"], c["observed_at"]


# ---------- 富山データ連携基盤（過去の日・富山県） ----------
_toyama_lock = threading.Lock()
_toyama_list = {"fetched": 0.0, "urls": {}}
_toyama_days = {}   # 日付 → {(観測所ID, 時刻): 行}


def _num(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def parse_toyama_csv(raw):
    """その日のCSVを、{(観測所ID, "YYYY-MM-DD HH:00:00"): 行} にする。欠測（deficiency_flag が 0 以外）は、入れない。"""
    rows = {}
    for row in csv.DictReader(io.StringIO(raw)):
        if row.get("deficiency_flag") not in ("0", ""):
            continue
        rows[(row["id"], row["ts"])] = row
    return rows


def toyama_stations(rows, date, hour):
    """読み込んだ行から、指定時刻の、観測所ごとの値を作る。

    6時間の降雪は、その時刻までの6時間分の「1時間降雪」を足す。6時間分そろわなければ None。
    """
    at = datetime.strptime("%s %02d" % (date, hour), "%Y-%m-%d %H")
    ts = at.strftime("%Y-%m-%d %H:00:00")
    out = []
    for (sid, row_ts), row in rows.items():
        depth = _num(row.get("snow_depth"))
        lat, lon = _num(row.get("lat")), _num(row.get("lon"))
        if row_ts != ts or depth is None or lat is None or lon is None:
            continue
        falls = []
        for back in range(6):
            r = rows.get((sid, (at - timedelta(hours=back)).strftime("%Y-%m-%d %H:00:00")))
            falls.append(_num(r.get("hour_fall_snow")) if r else None)
        out.append({
            "id": sid, "name": "富山 観測所" + sid, "pref": "富山県",
            "lat": round(lat, 5), "lon": round(lon, 5), "alt_m": None,
            "snow_depth_cm": depth,
            "snow1h_cm": falls[0],
            "snow6h_cm": None if None in falls else round(sum(falls), 1),
            "snow24h_cm": None,
            "temp_c": _num(row.get("temperature")),
        })
    return sorted(out, key=lambda s: s["id"])


def _toyama_urls():
    """日付ごとのCSVの場所（富山データ連携基盤の一覧）。1時間は、同じ一覧を使う。"""
    if not _toyama_list["urls"] or time.time() - _toyama_list["fetched"] > TOYAMA_LIST_CACHE_SEC:
        d = json.loads(http_get(TOYAMA_API + TOYAMA_PKG, 60).decode("utf-8"))
        urls = {}
        for r in d["result"]["resources"]:
            name = r.get("name", "")
            if name.startswith("nttdata-snowfall-post_") and name.endswith(".csv"):
                urls[name[len("nttdata-snowfall-post_"):-len(".csv")]] = r["url"]
        _toyama_list.update(fetched=time.time(), urls=urls)
    return _toyama_list["urls"]


def _toyama_day(date, must_exist=True):
    if date not in _toyama_days:
        url = _toyama_urls().get(date)
        if not url:
            if must_exist:
                raise RuntimeError("その日のデータがありません: %s" % date)
            return {}
        _toyama_days[date] = parse_toyama_csv(http_get(url, 120).decode("utf-8-sig"))
        while len(_toyama_days) > TOYAMA_DAYS_KEPT:
            _toyama_days.pop(next(iter(_toyama_days)))
    return _toyama_days[date]


def load_toyama(date, hour):
    """富山県の降積雪量データから、指定の日・時刻の、観測所ごとの値を取る。(観測所のリスト, 選べる日の範囲)"""
    with _toyama_lock:
        rows = dict(_toyama_day(date))
        if hour < 5:   # 6時間の降雪を出すのに、前の日の分も要る（無ければ、6時間の降雪は「データなし」）
            prev = (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
            rows.update(_toyama_day(prev, must_exist=False))
        days = sorted(_toyama_urls())
    stations = toyama_stations(rows, date, hour)
    if not stations:
        raise RuntimeError("その時刻のデータがありません: %s %02d時" % (date, hour))
    return stations, {"min": days[0], "max": days[-1]}


# ---------- 切り替え ----------
def get_snow(source, date="2026-02-01", hour=7):
    """積雪データを返す: {"source","source_label","observed_at","attribution","stations","available_dates"}。"""
    dates = None
    if source == "jma":
        stations, observed = load_jma_latest()
        if not stations:
            raise RuntimeError("いま、積雪を報告している観測所が、ありません（気象庁アメダス）。"
                               "データなしです。「安全」という意味では、ありません")
    elif source == "toyama":
        stations, dates = load_toyama(date, hour)
        observed = "%sT%02d:00:00+09:00" % (date, hour)
    else:
        raise ValueError("source は jma か toyama です")
    return {"source": source, "source_label": SOURCE_LABEL[source], "observed_at": observed,
            "attribution": ATTRIBUTION[source], "stations": stations, "available_dates": dates}
