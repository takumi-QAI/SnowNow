"""現在地から目的地までの、道（ルート）の「危険度」を比べるデモ（試作）。

危険度の考え方（Claudeの提案。係数は仮）:
  区間の危険度 = （100 − 除雪度） × （1 ＋ 0.1 × 勾配%）
  ルートの危険度 = 区間の危険度を、距離で重みづけして平均（最大の区間の危険度も表示）

使うデータ:
  - 道の候補:   OSRMの公開デモサーバー（無料。本番向きではない）
  - 標高（勾配）: 国土地理院の標高API（1mレーザー。利用条件は要確認）
  - 除雪度:     富山県の降積雪量データ（5分ごとの積雪深）の、最寄りの観測所の値から、仮に換算
                （積雪深0cm → 除雪度100、積雪深50cm以上 → 除雪度0。換算は、仮）
                ※本来は、車の端末の「白の割合」から出す除雪度を使う。まだ無いので、代わりに使う。

使い方:
  python route_danger.py                      （既定: 富山駅 → 立山町付近、2026-02-01 00時のデータ）
  python route_danger.py --date 2026-02-01 --hour 6
  python route_danger.py --from 137.2137 36.7013 --to 137.3041 36.5819
  python route_danger.py --source jma         （いまの積雪。全国。気象庁アメダス。積雪がない時期は、データなしで止まる）
  python route_danger.py --no-snow-data       （積雪データを使わず、除雪度を一定にする）

結果は route_danger_result.json にも保存する。
"""
import argparse
import json
import math
import time

import snow_data
from snow_data import http_get, snow_score_from_depth  # 積雪データの取得は snow_data.py にまとめた


def haversine(lon1, lat1, lon2, lat2):
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


_last_osrm = [0.0]


def get_routes(origin, dest):
    # OSRMの公開デモサーバーは「1秒に1リクエストまで」。連打されても超えないよう、間隔をあける
    wait = 1.2 - (time.time() - _last_osrm[0])
    if wait > 0:
        time.sleep(wait)
    _last_osrm[0] = time.time()
    url = ("https://router.project-osrm.org/route/v1/driving/%f,%f;%f,%f"
           "?alternatives=true&overview=full&geometries=geojson&steps=false" % (origin + dest))
    d = json.loads(http_get(url).decode("utf-8"))
    if d.get("code") != "Ok":
        raise RuntimeError("経路が取れません: %s" % d.get("code"))
    return d["routes"]


def sample_points(coords, step_m=400):
    """ルートの座標列から、約step_mごとの点（lon, lat, 累計距離m）を取る。"""
    pts = [(coords[0][0], coords[0][1], 0.0)]
    acc = 0.0
    last = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
        acc += haversine(lon1, lat1, lon2, lat2)
        if acc - last >= step_m:
            pts.append((lon2, lat2, acc))
            last = acc
    if pts[-1][2] < acc:
        pts.append((coords[-1][0], coords[-1][1], acc))
    return pts


_elev_cache = {}


def elevation(lon, lat):
    key = (round(lon, 5), round(lat, 5))
    if key in _elev_cache:
        return _elev_cache[key]
    url = ("https://cyberjapandata2.gsi.go.jp/general/dem/scripts/getelevation.php?lon=%f&lat=%f&outtype=JSON"
           % (lon, lat))
    time.sleep(0.3)  # 国土地理院「サーバに過度の負担を与えないでください」のため
    d = json.loads(http_get(url, 30).decode("utf-8"))
    e = d.get("elevation")
    e = float(e) if isinstance(e, (int, float)) else None
    _elev_cache[key] = e
    return e


def nearest_station(stations, lon, lat):
    best = min(stations, key=lambda s: haversine(lon, lat, s[0], s[1]))
    return best, haversine(lon, lat, best[0], best[1])


def analyze_route(route, stations, const_score):
    pts = sample_points(route["geometry"]["coordinates"])
    elevs = [elevation(p[0], p[1]) for p in pts]
    segs = []
    for i in range(len(pts) - 1):
        dist = pts[i + 1][2] - pts[i][2]
        if dist <= 0 or elevs[i] is None or elevs[i + 1] is None:
            continue
        grade = (elevs[i + 1] - elevs[i]) / dist * 100.0  # 勾配%（上りがプラス）
        mid_lon = (pts[i][0] + pts[i + 1][0]) / 2
        mid_lat = (pts[i][1] + pts[i + 1][1]) / 2
        if stations:
            st, dkm = nearest_station(stations, mid_lon, mid_lat)
            depth = st[2]
            score = snow_score_from_depth(depth)
            info = (st[3], round(dkm / 1000, 1), depth)
        else:
            score, info = const_score, None
        danger = (100.0 - score) * (1.0 + 0.1 * abs(grade))
        segs.append({"dist_m": round(dist), "grade_pct": round(grade, 1), "snow_score": round(score, 1),
                     "danger": round(danger, 1), "station": info,
                     "lon1": pts[i][0], "lat1": pts[i][1], "lon2": pts[i + 1][0], "lat2": pts[i + 1][1],
                     "elev1": elevs[i], "elev2": elevs[i + 1]})
    total = sum(s["dist_m"] for s in segs) or 1
    avg = sum(s["danger"] * s["dist_m"] for s in segs) / total
    worst = max(s["danger"] for s in segs) if segs else 0
    max_grade = max((abs(s["grade_pct"]) for s in segs), default=0)
    return {"distance_km": round(route["distance"] / 1000, 2), "duration_min": round(route["duration"] / 60, 1),
            "danger_avg": round(avg, 1), "danger_max": round(worst, 1), "max_grade_pct": round(max_grade, 1),
            "segments": segs}


def analyze(origin, dest, date="2026-02-01", hour=0, use_snow=True, const_score=80.0, source="toyama"):
    """出発地と目的地（lon, lat）から、道の候補ごとの危険度を計算して返す（地図のサーバーが使う）。

    source: "toyama"（過去の日。富山県のみ）／"jma"（いま。全国。date・hourは使わない）
    """
    snow = snow_data.get_snow(source, date, hour) if use_snow else None
    stations = snow["stations"] if snow else []
    routes = get_routes(tuple(origin), tuple(dest))
    results = []
    for i, r in enumerate(routes, 1):
        a = analyze_route(r, stations, const_score)
        a["name"] = "ルート%d" % i
        results.append(a)
    best = min(results, key=lambda a: a["danger_avg"])
    for a in results:
        a["recommended"] = a is best
    # 積雪データの観測所が、遠すぎないか（富山県の外だと、あてにならない）
    far = 0.0
    if stations:
        for a in results:
            for s in a["segments"]:
                if s["station"]:
                    far = max(far, s["station"][1])
    return {"origin": list(origin), "dest": list(dest), "date": date, "hour": hour,
            "source": source if snow else None,
            "observed_at": snow["observed_at"] if snow else None,
            "attribution": snow["attribution"] if snow else None,
            "max_station_km": round(far, 1), "routes": results}


def save_to_db(results, origin, dest, date, hour):
    import db
    conn = db.connect()
    run_id = time.strftime("%Y%m%d-%H%M%S")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    best = min(results, key=lambda a: a["danger_avg"])
    for a in results:
        conn.execute("INSERT OR REPLACE INTO route_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (run_id, a["name"], now, "%s %02d:00" % (date, hour),
                      origin[0], origin[1], dest[0], dest[1],
                      a["distance_km"], a["duration_min"], a["danger_avg"], a["danger_max"],
                      a["max_grade_pct"], 1 if a is best else 0))
        for seq, s in enumerate(a["segments"]):
            conn.execute("INSERT OR REPLACE INTO route_segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (run_id, a["name"], seq, s["lon1"], s["lat1"], s["lon2"], s["lat2"],
                          s["dist_m"], s["grade_pct"], s["snow_score"], s["danger"]))
    conn.commit()
    return run_id


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="origin", nargs=2, type=float, default=[137.2137, 36.7013], metavar=("LON", "LAT"))
    ap.add_argument("--to", dest="dest", nargs=2, type=float, default=[137.3041, 36.5819], metavar=("LON", "LAT"))
    ap.add_argument("--date", default="2026-02-01")
    ap.add_argument("--hour", type=int, default=0)
    ap.add_argument("--source", choices=["toyama", "jma"], default="toyama",
                    help="積雪データ: toyama=過去の日（富山県のみ）、jma=いま（全国。気象庁アメダス。日付は使わない）")
    ap.add_argument("--no-snow-data", action="store_true")
    ap.add_argument("--const-score", type=float, default=80.0, help="積雪データを使わない場合の除雪度")
    args = ap.parse_args()

    snow = None if args.no_snow_data else snow_data.get_snow(args.source, args.date, args.hour)
    stations = snow["stations"] if snow else []
    if stations:
        print("積雪データ（%s）: %s、観測所 %d か所" % (args.source, snow["observed_at"], len(stations)))
    routes = get_routes(tuple(args.origin), tuple(args.dest))
    print("道の候補: %d 本\n" % len(routes))
    results = []
    for i, r in enumerate(routes, 1):
        a = analyze_route(r, stations, args.const_score)
        a["name"] = "ルート%d" % i
        results.append(a)
    print("%-8s %8s %8s %12s %12s %10s" % ("", "距離km", "時間分", "危険度(平均)", "危険度(最大)", "最大勾配%"))
    for a in results:
        print("%-8s %8.2f %8.1f %12.1f %12.1f %10.1f" % (a["name"], a["distance_km"], a["duration_min"],
                                                        a["danger_avg"], a["danger_max"], a["max_grade_pct"]))
    best = min(results, key=lambda a: a["danger_avg"])
    print("\n→ 危険度（平均）が、一番小さい道: %s（%.1f）" % (best["name"], best["danger_avg"]))
    with open("route_danger_result.json", "w", encoding="utf-8") as fp:
        json.dump({"from": args.origin, "to": args.dest, "date": args.date, "hour": args.hour,
                   "snow_data": bool(stations), "routes": results}, fp, ensure_ascii=False, indent=1)
    print("保存: route_danger_result.json")

    # 手順③の結果を、データベースにも保存（フロント側が、ここから読む）
    import db
    conn = db.connect()
    run_id = time.strftime("%Y%m%d-%H%M%S")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for a in results:
        conn.execute("INSERT OR REPLACE INTO route_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (run_id, a["name"], now, "%s %02d:00" % (args.date, args.hour),
                      args.origin[0], args.origin[1], args.dest[0], args.dest[1],
                      a["distance_km"], a["duration_min"], a["danger_avg"], a["danger_max"],
                      a["max_grade_pct"], 1 if a is best else 0))
        for seq, s in enumerate(a["segments"]):
            conn.execute("INSERT OR REPLACE INTO route_segments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (run_id, a["name"], seq, s["lon1"], s["lat1"], s["lon2"], s["lat2"],
                          s["dist_m"], s["grade_pct"], s["snow_score"], s["danger"]))
    conn.commit()
    print("保存: demo.db（run_id=%s）" % run_id)


if __name__ == "__main__":
    main()
