"""除雪車の位置を、サーバーの中に、覚えておく（デモ用）。

位置を送ってくるのは、次のどれか（送り方は、同じ。server.py の POST /api/v1/plow-position）:
  source="sim"  … plow_sim.py が送る、疑似データ（作り物の動き）
  source="gps"  … 実機（Spresense）のGPS。段階③で、つなぐ（まだ未実装）

画面には、source を、必ず表示する（疑似データを、本物のGPSのように見せないため）。
古い位置は、「何秒前」と表示する（server.py の画面側）。

通信は、しない。時刻は、サーバーが受け取った時刻を使う（機械の時計がずれていても、困らない）。
"""
import threading
import time

SOURCES = {
    "sim": "疑似データ（作り物の動き）",
    "gps": "Spresenseの実機GPS",
}
TRAIL_MAX = 200          # 軌跡（動いた跡）として覚える点の数
VEHICLE_MAX = 20         # 同時に覚える除雪車の数（デモなので小さく）
STALE_SEC = 10           # これより古い位置は「古い」と画面に出す

_lock = threading.Lock()
_vehicles = {}           # id -> {"source","trail":[(lat,lon,time)]}


def _num(v, name, lo, hi):
    # bool は int の仲間なので、除く。nan / inf も、範囲の比較で外れる
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("%s は数字で送ってください" % name)
    v = float(v)
    if not lo <= v <= hi:
        raise ValueError("%s は %s〜%s の範囲です" % (name, lo, hi))
    return v


def update(data, now=None):
    """送られてきた位置（dict）を確かめて、覚える。形がおかしければ ValueError。"""
    if not isinstance(data, dict):
        raise ValueError("JSONの形が違います")
    lat = _num(data.get("lat"), "lat", -90, 90)
    lon = _num(data.get("lon"), "lon", -180, 180)
    source = data.get("source")
    if source not in SOURCES:
        raise ValueError("source は sim か gps です")
    vid = data.get("id", "plow-1")
    if not isinstance(vid, str) or not vid or len(vid) > 32 or not vid.replace("-", "").replace("_", "").isalnum():
        raise ValueError("id は、英数字と - _ だけ、32文字までです")
    now = time.time() if now is None else now
    with _lock:
        if vid not in _vehicles and len(_vehicles) >= VEHICLE_MAX:
            raise ValueError("除雪車の数が、多すぎます")
        v = _vehicles.setdefault(vid, {"source": source, "trail": []})
        if v["source"] != source:        # 疑似データから実機に変わったら、軌跡を捨てる（混ぜない）
            v["source"] = source
            v["trail"] = []
        v["trail"].append((lat, lon, now))
        del v["trail"][:-TRAIL_MAX]
    return {"id": vid, "lat": lat, "lon": lon, "source": source}


def snapshot(now=None):
    """いまの様子。画面が、一定の間隔で読む。位置が無ければ vehicles は空。"""
    now = time.time() if now is None else now
    out = []
    with _lock:
        for vid, v in sorted(_vehicles.items()):
            lat, lon, t = v["trail"][-1]
            age = max(0.0, now - t)
            out.append({
                "id": vid, "lat": lat, "lon": lon,
                "source": v["source"], "source_label": SOURCES[v["source"]],
                "age_sec": round(age, 1), "stale": age > STALE_SEC,
                "trail": [[a, b] for a, b, _ in v["trail"]],
            })
    return {"vehicles": out, "stale_after_sec": STALE_SEC}


def clear():
    with _lock:
        _vehicles.clear()
