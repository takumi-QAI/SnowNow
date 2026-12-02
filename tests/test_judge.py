"""judge.py（危険度の計算・判定）と priority.py（除雪優先度）の試験。"""
import unittest

import judge
import priority


def station(sid, depth, snow6h=0.0, temp=5.0, snow1h=0.0, lat=36.7, lon=137.2):
    return {"id": sid, "name": "観測所" + sid, "pref": "富山県", "lat": lat, "lon": lon, "alt_m": 10,
            "snow_depth_cm": depth, "snow1h_cm": snow1h, "snow6h_cm": snow6h, "snow24h_cm": None, "temp_c": temp}


class JudgeTest(unittest.TestCase):
    def test_points_add_up(self):
        # 積雪30cm（36点）＋ 6時間で4cm（10点）＋ 気温-1℃（15点）= 61点 → 中
        j = judge.judge(30, snow6h_cm=4, temp_c=-1.0)
        self.assertEqual(j["danger"], 61.0)
        self.assertEqual((j["level"], j["level_label"]), ("mid", "中"))
        self.assertEqual(len(j["reasons"]), 3)
        self.assertEqual(j["missing"], [])

    def test_each_part_has_upper_limit(self):
        j = judge.judge(300, snow6h_cm=80, temp_c=-10)
        self.assertEqual(j["danger"], 100.0)          # 60 + 25 + 15
        self.assertEqual(j["level"], "high")

    def test_levels_at_borders(self):
        self.assertEqual(judge.level_of(39.9), "low")
        self.assertEqual(judge.level_of(40), "mid")
        self.assertEqual(judge.level_of(69.9), "mid")
        self.assertEqual(judge.level_of(70), "high")

    def test_freeze_needs_snow_on_ground(self):
        self.assertEqual(judge.judge(0, 0, -5.0)["danger"], 0.0)       # 積雪が無ければ、凍結の点は足さない
        self.assertEqual(judge.judge(10, 0, 0.0)["danger"], 27.0)      # 12 + 15（0℃以下）
        self.assertEqual(judge.judge(10, 0, 1.5)["danger"], 19.0)      # 12 + 7（2℃以下）
        self.assertEqual(judge.judge(10, 0, 2.1)["danger"], 12.0)
        self.assertTrue(judge.judge(10, 0, 0.0)["freeze"])
        self.assertFalse(judge.judge(10, 0, 1.5)["freeze"])

    def test_missing_values_are_reported_not_treated_as_safe(self):
        j = judge.judge(20)
        self.assertEqual(j["danger"], 24.0)
        self.assertEqual(j["missing"], ["6時間の降雪", "気温"])

    def test_surge(self):
        self.assertTrue(judge.judge(5, snow6h_cm=2, snow1h_cm=3)["surge"])     # 1時間で3cm
        self.assertTrue(judge.judge(5, snow6h_cm=10)["surge"])                 # 6時間で10cm
        self.assertFalse(judge.judge(5, snow6h_cm=9, snow1h_cm=2)["surge"])
        self.assertFalse(judge.judge(5)["surge"])


class OverviewTest(unittest.TestCase):
    def setUp(self):
        self.judged = judge.judge_stations([
            station("A", 0), station("B", 20, temp=-2.0), station("C", 60, snow6h=12, temp=-1.0), station("D", 5)])

    def test_overview_takes_worst_level_and_extremes(self):
        o = judge.overview(self.judged)
        self.assertEqual((o["station_count"], o["snowy_count"]), (4, 3))
        self.assertEqual((o["level"], o["level_label"]), ("high", "高い"))
        self.assertEqual(o["counts"], {"high": 1, "mid": 0, "low": 3})
        self.assertEqual(o["max_depth"], {"value": 60, "id": "C", "name": "観測所C"})
        self.assertEqual(o["max_snow6h"]["id"], "C")
        self.assertEqual(o["min_temp"], {"value": -2.0, "id": "B", "name": "観測所B"})
        self.assertEqual((o["surge_count"], o["freeze_count"]), (1, 2))

    def test_overview_of_nothing_is_no_data(self):
        o = judge.overview([])
        self.assertEqual((o["station_count"], o["level"], o["level_label"]), (0, None, "データなし"))
        self.assertIsNone(o["max_depth"])

    def test_ranking_is_deepest_first_without_zero(self):
        self.assertEqual([s["id"] for s in judge.ranking(self.judged)], ["C", "B", "D"])
        self.assertEqual([s["id"] for s in judge.ranking(self.judged, 2)], ["C", "B"])

    def test_judge_stations_keeps_input(self):
        raw = [station("A", 10)]
        judge.judge_stations(raw)
        self.assertNotIn("danger", raw[0])


class PriorityTest(unittest.TestCase):
    NOW = 1_000_000.0

    def setUp(self):
        # C は危険度100、B は 39。除雪車は、30分前に、C のすぐ近くを通った
        self.judged = judge.judge_stations([
            station("B", 20, temp=-2.0, lat=36.60, lon=137.00),
            station("C", 60, snow6h=12, temp=-1.0, lat=36.70, lon=137.20)])
        self.plow_points = [{"id": "plow-1", "lat": 36.701, "lon": 137.201, "num_sat": 8, "t": self.NOW - 1800}]

    def test_unplowed_places_come_first(self):
        ranked = priority.prioritize(self.judged, [], self.NOW)
        self.assertEqual([s["id"] for s in ranked], ["C", "B"])
        self.assertEqual((ranked[0]["priority"], ranked[0]["priority_label"], ranked[0]["plowed"]), (100.0, "すぐ", False))

    def test_plowed_place_gets_lower_priority(self):
        ranked = {s["id"]: s for s in priority.prioritize(self.judged, self.plow_points, self.NOW)}
        self.assertEqual((ranked["C"]["priority"], ranked["C"]["priority_label"]), (40.0, "次に"))   # 100 × 0.4
        self.assertEqual((ranked["C"]["plowed"], ranked["C"]["plowed_min_ago"]), (True, 30))
        self.assertEqual((ranked["B"]["priority"], ranked["B"]["plowed"]), (39.0, False))            # 遠いので、そのまま

    def test_old_pass_does_not_count(self):
        old = [{**self.plow_points[0], "t": self.NOW - 4 * 3600}]      # 4時間前（3時間より古い）
        ranked = priority.prioritize(self.judged, old, self.NOW)
        self.assertFalse(any(s["plowed"] for s in ranked))


if __name__ == "__main__":
    unittest.main()
