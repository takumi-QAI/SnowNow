"""snow_data.py（積雪データの取得）の試験。通信は、しない（データの形は、実データを見て作った見本）。"""
import unittest

import snow_data

TABLE = {
    "55102": {"lat": [36, 42.5], "lon": [137, 12.1], "alt": 9, "kjName": "富山"},
    "15041": {"lat": [44, 16.9], "lon": [142, 9.4], "alt": 255, "kjName": "朱鞠内"},
    "12471": {"lat": [43, 43.5], "lon": [142, 56.8], "alt": 540, "kjName": "層雲峡"},
    "44132": {"lat": [35, 41.5], "lon": [139, 45.0], "alt": 25, "kjName": "東京"},
    "91197": {"lat": [26, 12.4], "lon": [127, 41.2], "alt": 28, "kjName": "那覇"},
}
NOT_OBSERVED = {"snow1h": [0, None], "snow6h": [0, None], "snow12h": [0, None], "snow24h": [0, None]}


class AmedasTest(unittest.TestCase):
    def test_parse_keeps_only_normal_snow_depth(self):
        data = {
            "15041": {"temp": [-0.3, 0], "snow": [43, 0], "snow1h": [0, 0], "snow6h": [1, 0], "snow24h": [11, 0]},
            "55102": {"temp": [15.5, 0], "snow": [0, 0], "snow1h": [0, 0], "snow6h": [0, 0], "snow24h": [0, 0]},
            "12471": {"snow": [26, 0], "snow1h": [0, 0], "snow6h": [0, 4], "snow24h": [14, 0]},   # 気温なし・6時間は資料不足
            "44132": {"temp": [12.0, 0], "snow": [None, 5], **NOT_OBSERVED},                       # 欠測
            "91197": {"temp": [22.0, 0], **NOT_OBSERVED},                                          # 積雪を測っていない
            "99999": {"snow": [10, 0]},                                                            # 観測所表に無い
        }
        got = {s["id"]: s for s in snow_data.parse_amedas(TABLE, data)}
        self.assertEqual(sorted(got), ["12471", "15041", "55102"])
        s = got["15041"]
        self.assertEqual((s["name"], s["pref"], s["alt_m"]), ("朱鞠内", "北海道", 255))
        self.assertAlmostEqual(s["lat"], 44 + 16.9 / 60, places=4)      # 度・分 → 度
        self.assertAlmostEqual(s["lon"], 142 + 9.4 / 60, places=4)
        self.assertEqual((s["snow_depth_cm"], s["snow6h_cm"], s["snow24h_cm"], s["temp_c"]), (43.0, 1.0, 11.0, -0.3))
        self.assertEqual(got["55102"]["snow_depth_cm"], 0.0)            # 観測された 0cm は、使う
        self.assertIsNone(got["12471"]["temp_c"])                       # 無い値は None（0 にしない）
        self.assertIsNone(got["12471"]["snow6h_cm"])                    # 品質が正常でない値は、使わない

    def test_pref_of(self):
        self.assertEqual(snow_data.pref_of("55102"), "富山県")
        self.assertEqual(snow_data.pref_of("14163"), "北海道")
        self.assertEqual(snow_data.pref_of("91197"), "沖縄県")
        self.assertEqual(snow_data.pref_of("00001"), "不明")

    def test_hours_are_rounded_down_to_the_hour(self):
        # 積雪は、正時のファイルにだけ入っている。14:50 のときは、14:00 と、その前の 13:00 を読む
        hours = [h.strftime("%Y%m%d%H%M%S") for h in snow_data.jma_hours("2026-12-02T14:50:00+09:00")]
        self.assertEqual(hours, ["20261202140000", "20261202130000"])
        hours = [h.strftime("%Y%m%d%H%M%S") for h in snow_data.jma_hours("2026-01-01T00:00:00+09:00")]
        self.assertEqual(hours, ["20260101000000", "20251231230000"])


TOYAMA_CSV = """deficiency_flag,hour_fall_snow,id,lat,lon,snow_depth,temperature,ts,txtDateTime
0,1.0,101,36.67417,136.87778,50.0,-1.0,2026-02-01 01:00:00,x
0,2.0,101,36.67417,136.87778,52.0,-1.5,2026-02-01 02:00:00,x
0,0.0,101,36.67417,136.87778,52.0,-1.8,2026-02-01 03:00:00,x
0,3.0,101,36.67417,136.87778,55.0,-2.0,2026-02-01 04:00:00,x
0,1.0,101,36.67417,136.87778,56.0,-2.1,2026-02-01 05:00:00,x
0,4.0,101,36.67417,136.87778,60.0,-2.2,2026-02-01 06:00:00,x
0,0.5,102,36.62486,136.79431,75.0,0.7,2026-02-01 06:00:00,x
1,,117,36.77611,136.98667,,,2026-02-01 06:00:00,x
"""


class ToyamaTest(unittest.TestCase):
    def setUp(self):
        self.rows = snow_data.parse_toyama_csv(TOYAMA_CSV)

    def test_missing_rows_are_dropped(self):
        self.assertEqual(len(self.rows), 7)                             # 欠測（flag=1）の観測所117は、入らない

    def test_stations_at_an_hour(self):
        got = {s["id"]: s for s in snow_data.toyama_stations(self.rows, "2026-02-01", 6)}
        self.assertEqual(sorted(got), ["101", "102"])
        s = got["101"]
        self.assertEqual((s["pref"], s["snow_depth_cm"], s["snow1h_cm"], s["temp_c"]), ("富山県", 60.0, 4.0, -2.2))
        self.assertEqual(s["snow6h_cm"], 11.0)                          # 1+2+0+3+1+4（01時〜06時）
        self.assertIsNone(got["102"]["snow6h_cm"])                      # 6時間分そろっていない → データなし

    def test_no_rows_at_other_hour(self):
        self.assertEqual(snow_data.toyama_stations(self.rows, "2026-02-01", 12), [])


class GetSnowTest(unittest.TestCase):
    def setUp(self):
        self.saved = snow_data.load_jma_latest

    def tearDown(self):
        snow_data.load_jma_latest = self.saved

    def test_no_station_means_no_data_not_safe(self):
        snow_data.load_jma_latest = lambda: ([], "2026-08-01T12:00:00+09:00")
        with self.assertRaises(RuntimeError) as cm:
            snow_data.get_snow("jma")
        self.assertIn("データなし", str(cm.exception))
        self.assertIn("「安全」という意味では、ありません", str(cm.exception))

    def test_result_has_attribution(self):
        snow_data.load_jma_latest = lambda: ([{"id": "55102"}], "2026-12-20T09:00:00+09:00")
        r = snow_data.get_snow("jma")
        self.assertEqual((r["source"], r["observed_at"]), ("jma", "2026-12-20T09:00:00+09:00"))
        self.assertIn("気象庁", r["attribution"])
        self.assertIn("加工して作成", r["attribution"])

    def test_unknown_source(self):
        with self.assertRaises(ValueError):
            snow_data.get_snow("xxx")


if __name__ == "__main__":
    unittest.main()
