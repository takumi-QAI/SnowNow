"""route_danger.py（道の危険度）の試験。道の候補と標高は、作った見本を使う（通信しない）。"""
import math
import unittest

import judge
import route_danger

NOW = 1_800_000_000.0


def station(sid, lat, lon, depth, temp=5.0, snow6h=0.0, snow1h=0.0):
    return {"id": sid, "name": "観測所" + sid, "pref": "富山県", "lat": lat, "lon": lon, "alt_m": 10,
            "snow_depth_cm": depth, "snow1h_cm": snow1h, "snow6h_cm": snow6h, "snow24h_cm": None, "temp_c": temp}


def line(lat, lon_from, lon_to, n=41):
    """緯度が同じで、東へ進む、まっすぐな道の座標（lon, lat）。"""
    return [[lon_from + (lon_to - lon_from) * i / (n - 1), lat] for i in range(n)]


def osrm_route(coords, minutes, leg_shares=(1.0,)):
    meters = sum(route_danger.haversine_m(a[1], a[0], b[1], b[0]) for a, b in zip(coords, coords[1:]))
    return {"geometry": {"coordinates": coords}, "distance": meters, "duration": minutes * 60,
            "legs": [{"distance": meters * s, "duration": minutes * 60 * s} for s in leg_shares]}


def flat(lon, lat, zoom):
    return 10.0


# 西（経度137.00）は雪なし、東（137.20）は積雪50cm・-1℃ → 危険度 75
STATIONS = judge.judge_stations([station("W", 36.70, 137.00, 0), station("E", 36.70, 137.20, 50, temp=-1.0)])
STOPS = [(137.00, 36.70), (137.20, 36.70)]


class RouteTest(unittest.TestCase):
    def analyze(self, routes, stops=STOPS, **kw):
        return route_danger.analyze(stops, STATIONS, now=NOW, elevation_of=kw.pop("elevation_of", flat),
                                    routes_of=lambda s: routes, **kw)

    def test_snow_starts_halfway(self):
        r = self.analyze([osrm_route(line(36.70, 137.00, 137.20), 20)])["routes"][0]
        self.assertAlmostEqual(r["distance_km"], 17.8, delta=0.2)
        self.assertAlmostEqual(r["snow_from_km"], 8.9, delta=0.5)       # 道の半分から、東の観測所（積雪あり）が近い
        self.assertAlmostEqual(r["snow_km"], 8.9, delta=0.5)
        self.assertEqual(r["snow_from_station"], "観測所E")
        self.assertAlmostEqual(r["danger_avg"], 37.5, delta=2)          # 半分が 0、半分が 75
        self.assertEqual((r["danger_max"], r["max_grade_pct"], r["plowed_km"]), (75.0, 0.0, 0.0))

    def test_slope_raises_danger(self):
        def slope(lon, lat, zoom):                                      # 東へ行くほど高い（約5%の上り）
            return (lon - 137.0) * 89000 * 0.05
        r = self.analyze([osrm_route(line(36.70, 137.00, 137.20), 20)], elevation_of=slope)["routes"][0]
        self.assertAlmostEqual(r["max_grade_pct"], 5.0, delta=0.3)
        self.assertEqual(r["danger_max"], 100.0)                        # 75 ×（1 + 0.1×5）= 112 → 上限100

    def test_recommends_lower_danger_then_faster(self):
        snowy = osrm_route(line(36.70, 137.00, 137.20), 20)
        north = osrm_route(line(36.78, 137.00, 137.20), 30)             # 北の道も、観測所の近さは同じ
        d = self.analyze([snowy, north])
        self.assertEqual([r["recommended"] for r in d["routes"]], [True, False])   # 危険度が同じなら、早く着く道
        self.assertIn("いまのおすすめは「ルート1」", d["advice"][0])

    def test_legs_with_waypoint(self):
        stops = [STOPS[0], (137.10, 36.70), STOPS[1]]
        r = self.analyze([osrm_route(line(36.70, 137.00, 137.20), 20, leg_shares=(0.5, 0.5))], stops=stops)["routes"][0]
        self.assertEqual(len(r["legs"]), 2)
        self.assertAlmostEqual(r["legs"][0]["danger_avg"], 0.0, delta=1)   # 前半は、雪なし
        self.assertAlmostEqual(r["legs"][1]["danger_avg"], 75.0, delta=1)  # 後半は、積雪あり
        self.assertEqual((r["legs"][0]["level"], r["legs"][1]["level"]), ("low", "high"))
        self.assertEqual({s["leg"] for s in r["segments"]}, {0, 1})

    def test_plowed_road_is_safer(self):
        # 除雪車が、30分前に、道の東の半分を通った（約110mごとに、位置を送った）
        passed = [{"id": "plow-1", "lat": 36.70, "lon": 137.10 + 0.00125 * i, "num_sat": 8, "t": NOW - 1800}
                  for i in range(81)]
        routes = [osrm_route(line(36.70, 137.00, 137.20), 20)]
        plain = self.analyze(routes)["routes"][0]
        plowed = self.analyze(routes, plow_points=passed)
        r = plowed["routes"][0]
        self.assertAlmostEqual(r["plowed_km"], 8.9, delta=0.6)
        self.assertAlmostEqual(r["danger_avg"], plain["danger_avg"] * 0.4, delta=2)
        self.assertTrue(any("除雪車が通っています" in a for a in plowed["advice"]))

    def test_arrival_notes_and_advice(self):
        d = self.analyze([osrm_route(line(36.70, 137.00, 137.20), 20)])
        note = d["arrival"][0]
        self.assertEqual((note["is_goal"], note["station"], note["snow_depth_cm"], note["level"]), (True, "観測所E", 50, "high"))
        text = " ".join(d["advice"])
        self.assertIn("出発から約9km（観測所E付近）で、積雪のある区間に入ります", text)
        self.assertIn("目的地の近く（観測所E）は、いま、積雪 50cm・気温 -1℃。着くときは、気を付けてください。", text)

    def test_free_plan_has_no_arrival_notes(self):
        d = self.analyze([osrm_route(line(36.70, 137.00, 137.20), 20)], with_arrival=False)
        self.assertEqual(d["arrival"], [])
        self.assertFalse(any("目的地の近く" in a for a in d["advice"]))

    def test_no_snow_on_the_way(self):
        d = route_danger.analyze(STOPS, judge.judge_stations([station("W", 36.70, 137.00, 0)]), now=NOW,
                                 elevation_of=flat, routes_of=lambda s: [osrm_route(line(36.70, 137.00, 137.20), 20)])
        self.assertIsNone(d["routes"][0]["snow_from_km"])
        self.assertIn("いま、積雪はありません", d["advice"][0])


class InputTest(unittest.TestCase):
    def test_check_stops(self):
        route_danger.check_stops(STOPS)
        for bad in ([STOPS[0]], STOPS * 5, [(100.0, 10.0), STOPS[1]], [STOPS[0], (137.0001, 36.70)],
                    [(130.4, 33.6), (141.35, 43.06)]):
            with self.assertRaises(ValueError):
                route_danger.check_stops(bad)

    def test_sampling_plan_gets_coarser_for_long_routes(self):
        self.assertEqual(route_danger.plan_sampling(20_000), (250, 14))
        step, zoom = route_danger.plan_sampling(360_000)
        self.assertEqual((round(step), zoom), (1125, 12))

    def test_tile_of_and_parse_dem(self):
        x, y, px, py = route_danger.tile_of(137.2137, 36.7013, 14)
        self.assertEqual((x, y), (14436, 6394))            # 富山駅のあたりのタイル（国土地理院の番号）
        self.assertTrue(0 <= px <= 255 and 0 <= py <= 255)
        tile = route_danger.parse_dem("\n".join(",".join(["e"] + ["7.5"] * 255) for _ in range(256)))
        self.assertTrue(math.isnan(tile[0]))               # e（データなし）は nan
        self.assertEqual(tile[1], 7.5)
        with self.assertRaises(ValueError):
            route_danger.parse_dem("1,2,3")


if __name__ == "__main__":
    unittest.main()
