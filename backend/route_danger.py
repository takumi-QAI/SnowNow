"""道（ルート）の危険度を計算する（ナビ）。経由地つき・長距離にも対応。

区間の危険度   = 一番近い観測所の危険度 ×（1 ＋ 0.1 × 勾配%）   … 上限100。坂がきついほど、危ない
                 直近3時間に、除雪車が 200m 以内を通った区間は、× 0.4（除雪ずみ。Pro・Max プランだけ）
ルートの危険度 = 区間の危険度を、距離で重みづけした平均（一番危ない区間の値も出す）
おすすめ       = 平均の危険度が、一番小さい道。差が小さい（5点きざみで同じ）ときは、早く着く道
                （出発地と目的地だけのとき、候補を比べる）

第2回Web会議（11/12）で出た案を、入れている:
  - 経由地の登録   … 一日で何か所も回る人（デイサービス・運送）向け。区間ごとの危険度を出す
  - 雪はどこから   … 積雪のない地域から来る人向け。積雪のある区間に入る地点と、その長さを出す
  - 到着地の一言   … 「到着時は○○なので、気を付けて」。到着地の近くの観測値から作る
                    （自分たちで予報は作らない。この後の予報は、気象庁のページを見てもらう）

使う外のデータ:
  - 道の候補    : OSRM の公開デモサーバー（1秒に1回まで。本番向きではない）
  - 標高（勾配）: 国土地理院の標高タイル（DEM10B のテキスト。1枚に 256×256 点）

係数（0.1 と 0.4）は、チームで決めた仮の値。標高は地面の高さなので、橋・トンネルでは、合わない。
"""
import bisect
import gzip
import json
import math
import threading
import time
import urllib.error
import urllib.request
from array import array

import plow
from geo import haversine_m
from judge import LEVEL_LABEL, level_of
from snow_data import UA, http_get

OSRM_URL = "https://router.project-osrm.org/route/v1/driving/%s" \
           "?alternatives=%s&overview=full&geometries=geojson&steps=false"
OSRM_MIN_INTERVAL = 1.2      # OSRM の公開サーバーは「1秒に1回まで」
ROUTE_CACHE_SEC = 1800       # 同じ地点の道は、30分は聞き直さない（自動更新で、何度も聞かないため）
ROUTE_CACHE_SIZE = 16
DEM_URL = "https://cyberjapandata.gsi.go.jp/xyz/dem/%d/%d/%d.txt"
DEM_TILES_KEPT = 96
STEP_M = 250                 # 道を、約250mごとの区間に分ける
MAX_SEGMENTS = 320           # 長い道は、区間を長くして、区間の数をこれ以下にする
GRADE_FACTOR = 0.1
TIE_STEP = 5                 # 危険度の平均が、この幅で同じなら「差が小さい」とみなす
PLOWED_RADIUS_M = 200        # 除雪車が、区間の真ん中から、この距離の中を通っていたら「除雪ずみ」
PLOWED_FACTOR = 0.4          # 除雪ずみの区間の危険度に、掛ける数
MIN_STOPS, MAX_STOPS = 2, 8  # 出発地 ＋ 経由地（6つまで）＋ 目的地
MAX_TOTAL_KM = 500           # 地点を順に結んだ直線の合計（大阪〜富山が、約250km）
JAPAN = (122.0, 20.0, 154.0, 46.0)   # 経度・緯度の範囲（西, 南, 東, 北）
FAR_STATION_KM = 20          # 観測所が、これより遠い区間があると、注意を出す

_osrm_lock = threading.Lock()
_last_osrm = [0.0]
_route_cache = {}
_dem_lock = threading.Lock()
_dem_tiles = {}


# ---------- 入力の確認 ----------
def check_stops(stops):
    """地点のリスト [(lon, lat), ...] を確かめる。おかしければ ValueError。"""
    if not MIN_STOPS <= len(stops) <= MAX_STOPS:
        raise ValueError("地点は、%d〜%dか所です（出発地・経由地・目的地）" % (MIN_STOPS, MAX_STOPS))
    for lon, lat in stops:
        if not (JAPAN[0] <= lon <= JAPAN[2] and JAPAN[1] <= lat <= JAPAN[3]):
            raise ValueError("日本の範囲の外の地点が、あります")
    hops = [haversine_m(a[1], a[0], b[1], b[0]) / 1000 for a, b in zip(stops, stops[1:])]
    if min(hops) < 0.1:
        raise ValueError("となり合う地点が、近すぎます")
    if sum(hops) > MAX_TOTAL_KM:
        raise ValueError("道のりが、長すぎます（直線の合計で %dkm まで。いまは %.0fkm）" % (MAX_TOTAL_KM, sum(hops)))


# ---------- 道の候補（OSRM） ----------
def get_routes(stops):
    """OSRM から、道を取る。出発地と目的地だけなら、候補を複数（比べるため）。"""
    key = ";".join("%.5f,%.5f" % (lon, lat) for lon, lat in stops)
    with _osrm_lock:
        hit = _route_cache.get(key)
        if hit and time.time() - hit[0] < ROUTE_CACHE_SEC:
            return hit[1]
        wait = OSRM_MIN_INTERVAL - (time.time() - _last_osrm[0])
        if wait > 0:
            time.sleep(wait)
        _last_osrm[0] = time.time()
        d = json.loads(http_get(OSRM_URL % (key, "true" if len(stops) == 2 else "false")).decode("utf-8"))
        if d.get("code") != "Ok":
            raise RuntimeError("道が見つかりません（%s）" % d.get("code"))
        _route_cache[key] = (time.time(), d["routes"])
        while len(_route_cache) > ROUTE_CACHE_SIZE:
            _route_cache.pop(next(iter(_route_cache)))
        return d["routes"]


# ---------- 標高（国土地理院の標高タイル） ----------
def plan_sampling(total_m):
    """道の長さから、区間の長さ（m）と、標高タイルのズームを決める。長い道ほど、粗くする。"""
    step = max(STEP_M, total_m / MAX_SEGMENTS)
    for zoom, longest_step in ((14, 300), (13, 600), (12, 1200)):
        if step <= longest_step:
            return step, zoom
    return step, 11


def tile_of(lon, lat, zoom):
    """緯度・経度から、タイルの番号（x, y）と、タイルの中の点の位置（px, py。0〜255）。"""
    n = 2 ** zoom
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return int(x), int(y), min(255, int((x - int(x)) * 256)), min(255, int((y - int(y)) * 256))


def parse_dem(text):
    """標高タイル（テキスト）を、256×256 の数の並びにする。海など、データが無い所（e）は nan。"""
    values = array("f")
    for line in text.splitlines():
        for v in line.split(","):
            try:
                values.append(float(v))
            except ValueError:
                values.append(math.nan)
    if len(values) != 256 * 256:
        raise ValueError("標高タイルの形が、想定と違います")
    return values


def _load_dem(zoom, x, y):
    req = urllib.request.Request(DEM_URL % (zoom, x, y), headers={**UA, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
    except urllib.error.HTTPError as e:
        if e.code == 404:        # タイルが無い（海の上など）
            return None
        raise
    return parse_dem(raw.decode("utf-8"))


def elevation(lon, lat, zoom=14):
    """その地点の標高（m）。データが無ければ None。"""
    x, y, px, py = tile_of(lon, lat, zoom)
    with _dem_lock:
        if (zoom, x, y) not in _dem_tiles:
            _dem_tiles[(zoom, x, y)] = _load_dem(zoom, x, y)
            while len(_dem_tiles) > DEM_TILES_KEPT:
                _dem_tiles.pop(next(iter(_dem_tiles)))
        tile = _dem_tiles[(zoom, x, y)]
    if tile is None:
        return None
    e = tile[py * 256 + px]
    return None if math.isnan(e) else e


# ---------- 危険度の計算 ----------
def sample_points(coords, step_m=STEP_M):
    """道の座標の列から、約 step_m ごとの点（lon, lat, 始点からの距離m）を取る。"""
    pts = [(coords[0][0], coords[0][1], 0.0)]
    acc = last = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        acc += haversine_m(lat1, lon1, lat2, lon2)
        if acc - last >= step_m:
            pts.append((lon2, lat2, acc))
            last = acc
    if pts[-1][2] < acc:
        pts.append((coords[-1][0], coords[-1][1], acc))
    return pts


def nearest_station(stations, lon, lat):
    """一番近い観測所と、そこまでの距離（m）。"""
    best = min(stations, key=lambda s: haversine_m(lat, lon, s["lat"], s["lon"]))
    return best, haversine_m(lat, lon, best["lat"], best["lon"])


def _weighted_danger(segs):
    """区間のリストの、距離で重みづけした危険度の平均。区間が無ければ None。"""
    total = sum(s["dist_m"] for s in segs)
    return round(sum(s["danger"] * s["dist_m"] for s in segs) / total, 1) if total else None


def _segments(route, stations, elevation_of, plow_points, now):
    """道を区間に分けて、区間ごとの勾配・危険度・積雪・除雪ずみか・何番目の行程か（leg）を出す。"""
    step, zoom = plan_sampling(route["distance"])
    pts = sample_points(route["geometry"]["coordinates"], step)
    elevs = [elevation_of(p[0], p[1], zoom) for p in pts]
    # 行程（leg）= 地点から次の地点まで。OSRM の行程の長さを、区間の距離に合わせて、境目を決める
    leg_m = [leg["distance"] for leg in route["legs"]]
    scale = pts[-1][2] / sum(leg_m) if sum(leg_m) else 1.0
    leg_ends = [sum(leg_m[:i + 1]) * scale for i in range(len(leg_m))]
    segs = []
    for i in range(len(pts) - 1):
        dist = pts[i + 1][2] - pts[i][2]
        if dist <= 0 or elevs[i] is None or elevs[i + 1] is None:
            continue
        grade = (elevs[i + 1] - elevs[i]) / dist * 100.0   # 勾配%（上りがプラス）
        mid_lon, mid_lat = (pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2
        st, far_m = nearest_station(stations, mid_lon, mid_lat)
        danger = min(100.0, st["danger"] * (1.0 + GRADE_FACTOR * abs(grade)))
        plowed = plow.passed_near(plow_points, mid_lat, mid_lon, PLOWED_RADIUS_M, now) is not None
        if plowed:
            danger *= PLOWED_FACTOR
        mid_m = (pts[i][2] + pts[i + 1][2]) / 2
        segs.append({"lon1": pts[i][0], "lat1": pts[i][1], "lon2": pts[i + 1][0], "lat2": pts[i + 1][1],
                     "start_m": round(pts[i][2]), "dist_m": round(dist), "grade_pct": round(grade, 1),
                     "danger": round(danger, 1), "level": level_of(danger),
                     "leg": min(bisect.bisect_left(leg_ends, mid_m), len(leg_m) - 1),
                     "station": st["name"], "station_km": round(far_m / 1000, 1),
                     "snow_cm": st["snow_depth_cm"], "plowed": plowed})
    return segs


def analyze_route(route, stations, elevation_of=elevation, plow_points=(), now=0.0):
    """1本の道の、危険度のまとめ・行程ごとのまとめ・積雪のある区間を返す。stations は、判定ずみの観測所。"""
    segs = _segments(route, stations, elevation_of, plow_points, now)
    if not segs:
        raise RuntimeError("標高が取れず、危険度を計算できませんでした")
    avg = _weighted_danger(segs)
    snowy = [s for s in segs if s["snow_cm"] > 0]
    legs = []
    for i, leg in enumerate(route["legs"]):
        mine = [s for s in segs if s["leg"] == i]
        leg_avg = _weighted_danger(mine)
        legs.append({"index": i, "distance_km": round(leg["distance"] / 1000, 1),
                     "duration_min": round(leg["duration"] / 60),
                     "danger_avg": leg_avg, "level": None if leg_avg is None else level_of(leg_avg),
                     "danger_max": max((s["danger"] for s in mine), default=None)})
    return {"distance_km": round(route["distance"] / 1000, 1), "duration_min": round(route["duration"] / 60),
            "danger_avg": avg, "level": level_of(avg),
            "danger_max": max(s["danger"] for s in segs),
            "max_grade_pct": max(abs(s["grade_pct"]) for s in segs),
            "max_station_km": max(s["station_km"] for s in segs),
            "snow_km": round(sum(s["dist_m"] for s in snowy) / 1000, 1),
            "snow_from_km": round(snowy[0]["start_m"] / 1000, 1) if snowy else None,
            "snow_from_station": snowy[0]["station"] if snowy else None,
            "plowed_km": round(sum(s["dist_m"] for s in segs if s["plowed"]) / 1000, 1),
            "legs": legs, "segments": segs}


# ---------- 到着地の様子と、一言 ----------
def arrival_notes(stops, stations):
    """出発地のほかの地点（経由地・目的地）について、一番近い観測所の、いまの観測値と判定。"""
    keys = ("snow_depth_cm", "snow1h_cm", "snow6h_cm", "temp_c", "danger", "level", "level_label", "surge", "freeze")
    notes = []
    for i, (lon, lat) in enumerate(stops[1:], 1):
        st, far_m = nearest_station(stations, lon, lat)
        notes.append({"stop": i, "is_goal": i == len(stops) - 1, "station": st["name"],
                      "station_km": round(far_m / 1000, 1), **{k: st.get(k) for k in keys}})
    return notes


def _now_text(note):
    """到着地の近くの観測値を、短い文にする（例: 積雪 65cm・気温 -1℃。この1時間で 3cm 増えました。）"""
    text = "積雪 %gcm" % note["snow_depth_cm"]
    if note["temp_c"] is not None:
        text += "・気温 %g℃" % note["temp_c"]
    text += "。"
    if note["snow1h_cm"] is not None and note["snow1h_cm"] >= 1:
        text += "この1時間で %gcm 増えました。" % note["snow1h_cm"]
    elif note["snow6h_cm"] is not None and note["snow6h_cm"] >= 1:
        text += "この6時間で %gcm 増えました。" % note["snow6h_cm"]
    return text


def advice(best, notes, compared):
    """画面に出す一言のリスト（おすすめ → 雪はどこから → 除雪ずみ → 到着地の様子）。"""
    out = []
    if compared > 1:
        out.append("いまのおすすめは「%s」です（危険度の平均 %g・%s）。"
                   % (best["name"], best["danger_avg"], LEVEL_LABEL[best["level"]]))
    if not best["snow_km"]:
        out.append("道の近くの観測所では、いま、積雪はありません。")
    else:
        if best["snow_from_km"] >= 1:
            start = "出発から約%.0fkm（%s付近）で、積雪のある区間に入ります" % (best["snow_from_km"], best["snow_from_station"])
        else:
            start = "出発地から、積雪のある区間です"
        out.append("%s（合計で約%.0fkm）。冬用タイヤやチェーンを、用意してください。" % (start, best["snow_km"]))
    if best["plowed_km"]:
        out.append("この道のうち、約%gkmは、直近%d時間に、除雪車が通っています。" % (best["plowed_km"], plow.TRAIL_HOURS))
    for n in notes:
        where = "目的地" if n["is_goal"] else "経由地%d" % n["stop"]
        careful = n["level"] != "low" or n["surge"] or n["freeze"]
        if n["is_goal"] or careful:
            out.append("%sの近く（%s）は、いま、%s%s"
                       % (where, n["station"], _now_text(n), "着くときは、気を付けてください。" if careful else ""))
    return out


# ---------- まとめて計算 ----------
def analyze(stops, stations, plow_points=(), with_arrival=True, now=None,
            elevation_of=elevation, routes_of=get_routes):
    """地点のリスト [(lon, lat), ...] から、道ごとの危険度と、一言を返す。stations は、判定ずみの観測所。

    plow_points : 直近の除雪車の位置（Pro・Max プラン）。空なら、除雪ずみの反映は、しない
    with_arrival: 到着地・経由地の近くの様子を、付けるか（Pro・Max プラン）
    """
    now = time.time() if now is None else now
    stops = [tuple(s) for s in stops]
    check_stops(stops)
    if not stations:
        raise RuntimeError("積雪のデータが無いので、計算できません")
    results = []
    for i, r in enumerate(routes_of(stops), 1):
        a = analyze_route(r, stations, elevation_of, plow_points, now)
        a["name"] = "ルート%d" % i
        results.append(a)
    best = min(results, key=lambda a: (round(a["danger_avg"] / TIE_STEP), a["duration_min"]))
    for a in results:
        a["recommended"] = a is best
    notes = arrival_notes(stops, stations) if with_arrival else []
    far = max(a["max_station_km"] for a in results)
    return {"stops": [list(s) for s in stops], "routes": results, "arrival": notes,
            "advice": advice(best, notes, len(results)),
            "max_station_km": far, "far_station": far > FAR_STATION_KM}
