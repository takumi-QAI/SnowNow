"""plow_position.py と、server.py の除雪車のAPIの試験（通信は、この PC の中だけ）。
使い方: python test_plow_position.py
"""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import plow_position as pp
import plow_sim


def raises(f, *a):
    try:
        f(*a)
    except ValueError:
        return True
    return False


def test_validation():
    pp.clear()
    ok = {"lat": 36.7, "lon": 137.2, "source": "sim"}
    assert pp.update(dict(ok), now=100)["id"] == "plow-1"
    assert raises(pp.update, {**ok, "lat": 91})
    assert raises(pp.update, {**ok, "lon": -181})
    assert raises(pp.update, {**ok, "lat": "36.7"})          # 文字は不可
    assert raises(pp.update, {**ok, "lat": True})            # true も不可
    assert raises(pp.update, {**ok, "lat": float("nan")})
    assert raises(pp.update, {**ok, "lat": float("inf")})
    assert raises(pp.update, {**ok, "source": "real"})
    assert raises(pp.update, {**{k: v for k, v in ok.items() if k != "lat"}})
    assert raises(pp.update, {**ok, "id": "../x"})
    assert raises(pp.update, {**ok, "id": "a" * 33})
    assert raises(pp.update, [1, 2])
    assert len(pp.snapshot(now=100)["vehicles"][0]["trail"]) == 1   # 失敗した送信は、覚えない


def test_age_and_stale():
    pp.clear()
    pp.update({"lat": 36.7, "lon": 137.2, "source": "sim"}, now=100)
    v = pp.snapshot(now=103)["vehicles"][0]
    assert v["age_sec"] == 3.0 and not v["stale"]
    v = pp.snapshot(now=100 + pp.STALE_SEC + 1)["vehicles"][0]
    assert v["stale"]
    assert v["source_label"] == pp.SOURCES["sim"]


def test_trail_cap_and_source_switch():
    pp.clear()
    for i in range(pp.TRAIL_MAX + 50):
        pp.update({"lat": 36 + i * 1e-4, "lon": 137, "source": "sim"}, now=i)
    assert len(pp.snapshot(now=999)["vehicles"][0]["trail"]) == pp.TRAIL_MAX
    pp.update({"lat": 36.5, "lon": 137, "source": "gps"}, now=1000)   # 疑似→実機: 軌跡は混ぜない
    v = pp.snapshot(now=1000)["vehicles"][0]
    assert v["source"] == "gps" and len(v["trail"]) == 1


def test_vehicle_limit():
    pp.clear()
    for i in range(pp.VEHICLE_MAX):
        pp.update({"id": "v%d" % i, "lat": 36, "lon": 137, "source": "sim"})
    assert raises(pp.update, {"id": "extra", "lat": 36, "lon": 137, "source": "sim"})
    pp.update({"id": "v0", "lat": 36.1, "lon": 137, "source": "sim"})  # 既にいる車は、更新できる


def test_sim_path():
    pts = plow_sim.load_path(2)
    assert len(pts) > 10
    length = plow_sim.total_m(pts)
    assert 15000 < length < 25000, length          # 約19km
    assert plow_sim.position_at(pts, 0) == pts[0]
    assert plow_sim.position_at(pts, length + 1000) == pts[-1]
    a = plow_sim.position_at(pts, length / 2)
    assert 36.5 < a[0] < 36.8 and 137.1 < a[1] < 137.4


def _server():
    import server
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/api/v1/plow-position" % srv.server_address[1]


def _post(url, body, ctype="application/json"):
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:               # 404 は、文字だけ（JSONではない）
            return e.code, raw.decode("utf-8")


def test_http():
    pp.clear()
    srv, url = _server()
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            assert json.loads(r.read())["vehicles"] == []
            assert r.headers["Cache-Control"] == "no-store"
        good = json.dumps({"lat": 36.7, "lon": 137.2, "source": "sim"}).encode()
        code, d = _post(url, good)
        assert code == 200 and d["ok"], (code, d)
        with urllib.request.urlopen(url, timeout=5) as r:
            v = json.loads(r.read())["vehicles"][0]
            assert v["lat"] == 36.7 and v["source"] == "sim"
        assert _post(url, good, "text/plain")[0] == 400                 # JSONの宣言なし
        assert _post(url, b"{broken", )[0] == 400                       # 壊れたJSON
        assert _post(url, b"\xff\xfe")[0] == 400                        # 文字コードが違う
        assert _post(url, b"")[0] == 400                                # 空
        assert _post(url, b"x" * 2000)[0] == 400                        # 大きすぎる
        bad = json.dumps({"lat": 999, "lon": 137.2, "source": "sim"}).encode()
        assert _post(url, bad)[0] == 400
        assert _post(url.replace("plow-position", "other"), good)[0] == 404
    finally:
        srv.shutdown()


if __name__ == "__main__":
    fs = [f for n, f in sorted(globals().items()) if n.startswith("test_")]
    for f in fs:
        f()
        print("OK", f.__name__)
    print("全部OK（%d件）" % len(fs))
