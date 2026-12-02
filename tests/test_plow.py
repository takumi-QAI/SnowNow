"""plow.py（除雪車の位置）と kintone_client.py の試験。kintone の代わりに、試験用のサーバー（fake_kintone.py）を使う。"""
import unittest

import kintone_client
import plow
from tests.fake_kintone import FakeKintone

NOW = 1_800_000_000.0   # 試験の中の「いま」（2027-01-15 17:00:00 +09:00）


def record(device_id="plow-1", lat="36.7000", lon="137.2000", num_sat="8", measured_at="2027-01-15T17:00:00+09:00"):
    fields = {"device_id": device_id, "lat": lat, "lon": lon, "num_sat": num_sat, "measured_at": measured_at}
    return {k: {"value": v} for k, v in fields.items()}


class ParseRecordTest(unittest.TestCase):
    def test_good_record(self):
        p = plow.parse_record(record())
        self.assertEqual((p["id"], p["lat"], p["lon"], p["num_sat"], p["t"]), ("plow-1", 36.7, 137.2, 8, NOW))

    def test_time_without_zone_is_japan_time(self):
        self.assertEqual(plow.parse_record(record(measured_at="2027-01-15T17:00:00"))["t"], NOW)
        self.assertEqual(plow.parse_record(record(measured_at="2027-01-15T08:00:00Z"))["t"], NOW)

    def test_bad_records_are_rejected(self):
        for bad in (record(lat="91"), record(lon="-181"), record(lat=""), record(lat="nan"), record(device_id=""),
                    record(device_id="x" * 33), record(measured_at="きのう"), {"lat": {"value": "36.7"}}, {}):
            self.assertIsNone(plow.parse_record(bad), bad)

    def test_missing_satellite_count_is_allowed(self):
        self.assertIsNone(plow.parse_record(record(num_sat=""))["num_sat"])


class VehiclesTest(unittest.TestCase):
    def point(self, sec_ago, lat=36.7, lon=137.2, vid="plow-1"):
        return {"id": vid, "lat": lat, "lon": lon, "num_sat": 8, "t": NOW - sec_ago}

    def test_moving_vehicle(self):
        # 20秒で、北へ約111m → 時速 約20km
        v = plow.vehicles_from_points([self.point(25, 36.700), self.point(5, 36.701)], NOW)[0]
        self.assertEqual((v["status"], v["status_label"], v["stale"], v["age_sec"]), ("moving", "移動中", False, 5))
        self.assertAlmostEqual(v["speed_kmh"], 20.0, delta=0.5)
        self.assertEqual(v["trail"], [[36.7, 137.2], [36.701, 137.2]])
        self.assertAlmostEqual(v["trail_km"], 0.11, delta=0.01)
        self.assertEqual(v["measured_at"], "2027-01-15T16:59:55+09:00")

    def test_stopped_and_stale(self):
        stopped = plow.vehicles_from_points([self.point(30), self.point(10)], NOW)[0]
        self.assertEqual((stopped["status"], stopped["speed_kmh"]), ("stopped", 0.0))
        stale = plow.vehicles_from_points([self.point(plow.STALE_SEC + 1)], NOW)[0]
        self.assertEqual((stale["status"], stale["status_label"], stale["stale"]), ("stale", "古い位置", True))

    def test_trail_keeps_only_recent_hours(self):
        old, new = plow.TRAIL_HOURS * 3600 + 60, 10
        v = plow.vehicles_from_points([self.point(old, 36.5), self.point(new, 36.7)], NOW)[0]
        self.assertEqual(v["trail"], [[36.7, 137.2]])
        self.assertIsNone(v["speed_kmh"])              # 2点の間が空きすぎているので、速さは出さない

    def test_vehicles_are_separate_and_sorted(self):
        vs = plow.vehicles_from_points([self.point(5, vid="b"), self.point(5, vid="a")], NOW)
        self.assertEqual([v["id"] for v in vs], ["a", "b"])

    def test_passed_near(self):
        pts = [self.point(600, 36.7000, 137.2000), self.point(60, 36.7100, 137.2000)]
        self.assertEqual(plow.passed_near(pts, 36.7001, 137.2001, 200, NOW), 600)     # 近くを通ったのは、10分前
        self.assertIsNone(plow.passed_near(pts, 36.8, 137.2, 200, NOW))               # 遠い
        self.assertIsNone(plow.passed_near([self.point(4 * 3600)], 36.7, 137.2, 200, NOW))   # 古い


class PlowStoreTest(unittest.TestCase):
    def test_reads_at_most_once_per_interval_and_keeps_last_good(self):
        calls = []

        def fetch():
            calls.append(1)
            if len(calls) == 2:
                raise kintone_client.KintoneError("kintone につながりません（試験）")
            return [record(), {"broken": {"value": "x"}}]

        store = plow.PlowStore(fetch, min_interval=20)
        first = store.snapshot(NOW)
        self.assertEqual((len(first["vehicles"]), first["skipped"], first["error"]), (1, 1, None))
        store.snapshot(NOW + 5)
        self.assertEqual(len(calls), 1)                     # 20秒たつまでは、読みに行かない
        failed = store.snapshot(NOW + 25)
        self.assertEqual(len(calls), 2)
        self.assertIn("つながりません", failed["error"])
        self.assertEqual(len(failed["vehicles"]), 1)        # 最後に読めた位置は、残す
        self.assertEqual(len(store.recent_points(NOW + 30)), 1)


class KintoneClientTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeKintone(token="view-token")
        self.addCleanup(self.fake.close)

    def test_get_records_and_store(self):
        self.fake.add(device_id="plow-1", lat=36.7, lon=137.2, num_sat=7, measured_at="2027-01-15T16:59:40+09:00")
        self.fake.add(device_id="plow-1", lat=36.701, lon=137.2, num_sat=8, measured_at="2027-01-15T17:00:00+09:00")
        records = kintone_client.get_records(self.fake.base_url, 12, "view-token", plow.QUERY, plow.FIELDS)
        self.assertEqual(len(records), 2)
        method, path, headers = self.fake.requests[-1]
        self.assertEqual(method, "GET")
        self.assertIn("app=12", path)
        self.assertIn("order+by+%24id+desc+limit+500", path)
        self.assertIn("fields%5B0%5D=device_id", path)
        self.assertNotIn("Content-Type", headers)           # GET では、Content-Type を付けない
        store = plow.PlowStore(lambda: records)
        self.assertEqual(store.snapshot(NOW)["vehicles"][0]["status"], "moving")

    def test_wrong_token_gives_readable_error_without_the_token(self):
        with self.assertRaises(kintone_client.KintoneError) as cm:
            kintone_client.get_records(self.fake.base_url, 12, "wrong-secret-token", plow.QUERY)
        self.assertIn("HTTP 520", str(cm.exception))
        self.assertIn("GAIA_IA02", str(cm.exception))
        self.assertNotIn("wrong-secret-token", str(cm.exception))

    def test_cannot_connect(self):
        self.fake.close()
        with self.assertRaises(kintone_client.KintoneError) as cm:
            kintone_client.get_records(self.fake.base_url, 12, "view-token", plow.QUERY, timeout=3)
        self.assertIn("つながりません", str(cm.exception))

    def test_only_https_or_this_pc(self):
        with self.assertRaises(kintone_client.KintoneError):
            kintone_client.get_records("http://example.cybozu.com", 12, "t", plow.QUERY)
        kintone_client.check_base_url("https://example.cybozu.com")

    def test_is_configured(self):
        ok = ("https://example.cybozu.com", "12", "abc")
        self.assertTrue(kintone_client.is_configured(*ok))
        self.assertFalse(kintone_client.is_configured("https://YOUR_SUBDOMAIN.cybozu.com", "12", "abc"))
        self.assertFalse(kintone_client.is_configured(ok[0], "YOUR_APP_ID", "abc"))
        self.assertFalse(kintone_client.is_configured(ok[0], "12", ""))


if __name__ == "__main__":
    unittest.main()
