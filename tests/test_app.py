"""app.py（Webサーバー・API）の試験。積雪データ・kintone・道の計算は、作った見本に差し替える（通信は、この PC の中だけ）。"""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import app
import plow
import snow_data


def station(sid, name, pref, lat, lon, depth, temp, snow6h=0.0):
    return {"id": sid, "name": name, "pref": pref, "lat": lat, "lon": lon, "alt_m": 10,
            "snow_depth_cm": depth, "snow1h_cm": 0.0, "snow6h_cm": snow6h, "snow24h_cm": None, "temp_c": temp}


STATIONS = [
    station("15041", "朱鞠内", "北海道", 44.28, 142.16, 43.0, -0.3, 1.0),
    station("55102", "富山", "富山県", 36.708, 137.202, 60.0, -1.0, 12.0),
    station("55141", "砺波", "富山県", 36.61, 136.955, 10.0, 3.0),
    station("55091", "伏木", "富山県", 36.792, 137.055, 0.0, 4.0),
]


def fake_get_snow(source, date="2026-02-01", hour=7):
    if source not in snow_data.SOURCE_LABEL:
        raise ValueError("source は jma か toyama です")
    return {"source": source, "source_label": snow_data.SOURCE_LABEL[source],
            "observed_at": "2026-12-20T09:00:00+09:00", "attribution": snow_data.ATTRIBUTION[source],
            "stations": [dict(s) for s in STATIONS], "available_dates": None}


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved_log = app.Handler.log_message
        app.Handler.log_message = lambda *args: None      # 試験の間は、アクセスのログを出さない
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        app.Handler.log_message = cls.saved_log

    def setUp(self):
        self.saved = (snow_data.get_snow, app.PLOWS, app.route_danger.analyze)
        snow_data.get_snow = fake_get_snow
        app.PLOWS = None

    def tearDown(self):
        snow_data.get_snow, app.PLOWS, app.route_danger.analyze = self.saved

    def get(self, path):
        """(状態コード, Content-Type, 中身) を返す。JSON なら、中身は dict。"""
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                code, ctype, body = r.status, r.headers["Content-Type"], r.read()
        except urllib.error.HTTPError as e:
            code, ctype, body = e.code, e.headers["Content-Type"], e.read()
        return code, ctype, json.loads(body) if "json" in ctype else body.decode("utf-8")

    def connect_plow(self, sec_ago=30, lat=36.708, lon=137.202):
        """除雪車が、sec_ago 秒前に、その場所にいたことにする。"""
        when = time.strftime("%Y-%m-%dT%H:%M:%S+09:00", time.gmtime(time.time() - sec_ago + 9 * 3600))
        fields = {"device_id": "plow-1", "lat": lat, "lon": lon, "num_sat": 8, "measured_at": when}
        app.PLOWS = plow.PlowStore(lambda: [{k: {"value": str(v)} for k, v in fields.items()}])

    # ---- 画面のファイル ----
    def test_serves_frontend_files(self):
        code, ctype, body = self.get("/")
        self.assertEqual((code, ctype), (200, "text/html; charset=utf-8"))
        self.assertIn("SnowNow", body)
        self.assertEqual(self.get("/js/main.js")[:2], (200, "text/javascript; charset=utf-8"))
        self.assertEqual(self.get("/css/style.css")[:2], (200, "text/css; charset=utf-8"))

    def test_does_not_serve_files_outside_frontend(self):
        for path in ("/../backend/app.py", "/%2e%2e/backend/app.py", "/..%2f.env", "/../.env", "/nothing.html", "/js"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertIsNone(app.static_file("/../README.md"))

    # ---- 積雪安全マップ ----
    def test_snow_summary_for_a_prefecture(self):
        code, _, d = self.get("/api/v1/snow?pref=" + urllib.parse.quote("富山県"))
        self.assertEqual(code, 200)
        self.assertEqual(len(d["stations"]), 4)                          # 地図には、全部の観測所を出す
        self.assertEqual([r["name"] for r in d["regions"]], ["北海道", "富山県"])
        o = d["overview"]                                                # まとめは、選んだ県だけ
        self.assertEqual((o["station_count"], o["snowy_count"], o["level_label"]), (3, 2, "高い"))
        self.assertEqual(o["max_depth"]["name"], "富山")
        self.assertEqual([s["name"] for s in d["ranking"]], ["富山", "砺波"])
        self.assertEqual(d["national_ranking"][0]["name"], "富山")
        self.assertIn("気象庁", d["attribution"])

    def test_bad_parameters_give_400(self):
        for query in ("source=x", "source=toyama&date=2026-13-01", "hour=24", "hour=abc"):
            code, _, d = self.get("/api/v1/snow?" + query)
            self.assertEqual(code, 400, query)
            self.assertIn("error", d)

    def test_no_data_is_an_error_not_safe(self):
        def no_data(*args):
            raise RuntimeError("データなしです。「安全」という意味では、ありません")
        snow_data.get_snow = no_data
        code, _, d = self.get("/api/v1/snow")
        self.assertEqual(code, 503)
        self.assertIn("データなし", d["error"])

    def test_danger_points(self):
        _, _, d = self.get("/api/v1/danger-points?pref=" + urllib.parse.quote("北海道"))
        self.assertEqual((d["count"], d["points"][0]["name"]), (1, "朱鞠内"))
        self.assertIn("danger", d["points"][0])

    # ---- 除雪車・除雪優先度 ----
    def test_plows_not_configured(self):
        _, _, d = self.get("/api/v1/plows")
        self.assertEqual((d["configured"], d["vehicles"]), (False, []))
        self.assertIn(".env", d["message"])

    def test_plows_and_priority(self):
        _, _, before = self.get("/api/v1/plow-priority?pref=" + urllib.parse.quote("富山県"))
        self.assertEqual([s["name"] for s in before["points"]], ["富山", "砺波", "伏木"])
        self.assertEqual((before["plows_used"], before["points"][0]["priority"]), (False, 100.0))

        self.connect_plow()                                              # 除雪車が、富山の観測所の近くを通った
        _, _, v = self.get("/api/v1/plows")
        self.assertEqual((v["configured"], v["vehicles"][0]["id"], v["vehicles"][0]["stale"]), (True, "plow-1", False))
        _, _, after = self.get("/api/v1/plow-priority?pref=" + urllib.parse.quote("富山県"))
        toyama = [s for s in after["points"] if s["name"] == "富山"][0]
        self.assertEqual((after["plows_used"], after["plowed_count"]), (True, 1))
        self.assertEqual((toyama["plowed"], toyama["priority"], toyama["priority_label"]), (True, 40.0, "次に"))

    def test_past_day_does_not_use_current_plows(self):
        self.connect_plow()
        _, _, d = self.get("/api/v1/plow-priority?source=toyama")
        self.assertEqual((d["plows_used"], d["plowed_count"]), (False, 0))

    # ---- ナビと、料金プラン ----
    def test_plans(self):
        _, _, d = self.get("/api/v1/plans")
        self.assertEqual([p["id"] for p in d["plans"]], ["free", "pro", "max"])
        self.assertEqual([p["id"] for p in d["plans"] if p["recommended"]], ["pro"])   # 主に使ってもらうのは Pro

    def test_route_differs_by_plan(self):
        seen = {}

        def fake_analyze(stops, stations, plow_points, with_arrival):
            seen.update(stops=len(stops), plow_points=len(plow_points), with_arrival=with_arrival)
            return {"routes": []}
        app.route_danger.analyze = fake_analyze
        self.connect_plow()
        two, three = "stops=137.2,36.7;137.3,36.6", "stops=137.2,36.7;137.25,36.65;137.3,36.6"

        code, _, d = self.get("/api/v1/route?" + two)                    # 無料: 除雪ずみ・到着地の様子は、無し
        self.assertEqual((code, d["plan"]), (200, "free"))
        self.assertEqual(seen, {"stops": 2, "plow_points": 0, "with_arrival": False})

        code, _, d = self.get("/api/v1/route?" + three)                  # 無料: 経由地は、使えない
        self.assertEqual(code, 400)
        self.assertIn("Pro プラン", d["error"])

        code, _, d = self.get("/api/v1/route?plan=pro&" + three)         # Pro: 経由地・除雪ずみ・到着地の様子
        self.assertEqual((code, d["plan"]), (200, "pro"))
        self.assertEqual(seen, {"stops": 3, "plow_points": 1, "with_arrival": True})

        self.assertEqual(self.get("/api/v1/route?plan=gold&" + two)[0], 400)
        self.assertEqual(self.get("/api/v1/route?stops=abc")[0], 400)
        self.assertEqual(self.get("/api/v1/route?" + two.replace("137.3,36.6", "137.2,36.7"))[0], 400)   # 近すぎる


class SettingsTest(unittest.TestCase):
    def test_load_env(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("# 見本\nKINTONE_BASE_URL = https://example.cybozu.com\nKINTONE_APP_ID=\"12\"\n\nこの行は無視\n",
                            encoding="utf-8")
            env = app.load_env(path)
            self.assertEqual((env["KINTONE_BASE_URL"], env["KINTONE_APP_ID"]), ("https://example.cybozu.com", "12"))
            self.assertEqual(app.load_env(Path(folder) / "nothing"), app.load_env(Path(folder) / "also-nothing"))


if __name__ == "__main__":
    unittest.main()
