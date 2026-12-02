"""疑似データで、除雪車が走っているように、位置をサーバーへ送り続ける（デモ用）。

使い方（server.py を動かしたまま、別のターミナルで。実装フォルダで）:
  python plow_sim.py
  python plow_sim.py --route 2 --speed-kmh 200 --loop
止めるときは Ctrl+C。

動き: route_danger_result.json にある、富山駅 → 立山町付近の道（OSRMで求めた道）を、
      除雪車が走る想定で、1秒ごとに、位置を送る。
注意: これは、作り物の動き。本物のGPSでも、本物の除雪車でもない。
      画面には「疑似データ」と出る（source="sim"）。早送りしている（既定は 300 km/h 相当）。
後で: 実機のSpresenseのGPSをつなぐときは、この送り方（POST /api/v1/plow-position）を、
      そのまま使い、source を "gps" にする（段階③）。
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def load_path(route_index, path=None):
    """route_danger_result.json から、道の点列 [(lat, lon), ...] を取り出す。"""
    path = path or os.path.join(HERE, "route_danger_result.json")
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    routes = d["routes"]
    if not 1 <= route_index <= len(routes):
        raise ValueError("route は 1〜%d です" % len(routes))
    segs = routes[route_index - 1]["segments"]
    pts = [(segs[0]["lat1"], segs[0]["lon1"])]
    for s in segs:
        pts.append((s["lat2"], s["lon2"]))
    return pts


def position_at(pts, dist_m):
    """道の始点から dist_m 進んだ位置（lat, lon）。終点を過ぎたら、終点。"""
    left = dist_m
    for (a, b), (c, d) in zip(pts, pts[1:]):
        seg = haversine_m(a, b, c, d)
        if seg > 0 and left <= seg:
            f = left / seg
            return a + (c - a) * f, b + (d - b) * f
        left -= seg
    return pts[-1]


def total_m(pts):
    return sum(haversine_m(a, b, c, d) for (a, b), (c, d) in zip(pts, pts[1:]))


def post(url, lat, lon, vid):
    body = json.dumps({"id": vid, "lat": lat, "lon": lon, "source": "sim"}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status


def main():
    ap = argparse.ArgumentParser(description="除雪車の疑似データを送る（デモ用）")
    ap.add_argument("--url", default="http://localhost:8000/api/v1/plow-position")
    ap.add_argument("--route", type=int, default=2, help="使う道（1か2。既定 2）")
    ap.add_argument("--speed-kmh", type=float, default=300, help="早送りの速さ（既定 300）")
    ap.add_argument("--interval", type=float, default=1.0, help="送る間隔（秒。既定 1）")
    ap.add_argument("--id", default="plow-1")
    ap.add_argument("--loop", action="store_true", help="終点に着いたら、始点から、くり返す")
    a = ap.parse_args()
    if a.speed_kmh <= 0 or a.interval <= 0:
        sys.exit("speed-kmh と interval は、0より大きくしてください")
    if not a.url.startswith("http://localhost:") and not a.url.startswith("http://127.0.0.1:"):
        sys.exit("送り先は、この PC の server.py（localhost）だけにしています")

    pts = load_path(a.route)
    length = total_m(pts)
    step = a.speed_kmh / 3.6 * a.interval
    print("疑似データを送ります（道%d、全長 %.1f km、早送り %g km/h 相当）。止めるときは Ctrl+C" %
          (a.route, length / 1000, a.speed_kmh))
    dist = 0.0
    try:
        while True:
            lat, lon = position_at(pts, dist)
            try:
                post(a.url, lat, lon, a.id)
            except Exception as e:
                print("  送れませんでした（server.py は動いていますか？）: %s" % e)
            if dist >= length:
                if not a.loop:
                    print("終点に着きました")
                    break
                dist = 0.0
            else:
                dist = min(dist + step, length)
            time.sleep(a.interval)
    except KeyboardInterrupt:
        print("\n停止しました")


if __name__ == "__main__":
    main()
