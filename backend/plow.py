"""除雪車の位置（kintone のレコード）を、画面に出す形にする。通信は fetch（app.py が渡す関数）に任せる。

流れ: Spresense（GPS）→ M5 AtomS3R → kintone（device/atoms3r_sender が、Wi-Fi で、20秒ごとに追加）
      kintone → app.py（このファイル。20秒に1回まで読む）→ 画面

kintone の1レコード（フィールドコード）:
  device_id（文字列）, lat（数値）, lon（数値）, num_sat（数値）, measured_at（文字列。例 2026-12-02T15:10:20+09:00）
  ※ measured_at を「日時」フィールドにしないのは、kintone の日時は「分」までで、秒が消えるから。

決めたこと:
  - 最後の位置が STALE_SEC より古い車は、「古い位置」と出す（いまの位置とは限らないため）。
  - 通った跡は、直近 TRAIL_HOURS 時間の分だけ出す（除雪してから時間がたつと、また積もるため）。
  - 形のおかしいレコードは、使わずに数える（skipped）。
"""
import threading
import time
from datetime import datetime, timedelta, timezone

from geo import haversine_m

FIELDS = ("device_id", "lat", "lon", "num_sat", "measured_at")
QUERY = "order by $id desc limit 500"   # 新しい順に、最大500件（kintone の1回の上限）
MIN_INTERVAL_SEC = 20    # kintone を読むのは、20秒に1回まで（APIは、1アプリにつき1日1万回まで）
STALE_SEC = 60           # これより古い位置は「古い位置」（20秒ごとの送信が、3回続けて届かない）
TRAIL_HOURS = 3
TRAIL_MAX = 200
MOVING_KMH = 2.0         # これ以上の速さなら「移動中」（GPSの誤差で、止まっていても少し動いて見える）
SPEED_GAP_MAX_SEC = 300  # 2点の間が、これより空いていたら、速さは出さない
JST = timezone(timedelta(hours=9))


def _value(rec, code):
    v = rec.get(code)
    return v.get("value") if isinstance(v, dict) else None


def parse_record(rec):
    """kintone の1レコードを {"id","lat","lon","num_sat","t"} にする。形がおかしければ None。"""
    try:
        vid = _value(rec, "device_id")
        lat, lon = float(_value(rec, "lat")), float(_value(rec, "lon"))
        text = str(_value(rec, "measured_at")).replace("Z", "+00:00")
        when = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(vid, str) or not vid or len(vid) > 32:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):   # nan も、ここで外れる
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=JST)
    try:
        num_sat = int(float(_value(rec, "num_sat")))
    except (TypeError, ValueError):
        num_sat = None
    return {"id": vid, "lat": lat, "lon": lon, "num_sat": num_sat, "t": when.timestamp()}


def vehicles_from_points(points, now):
    """位置の点のリストから、車ごとの「いまの様子」を作る。"""
    by_id = {}
    for p in points:
        by_id.setdefault(p["id"], []).append(p)
    out = []
    for vid in sorted(by_id):
        pts = sorted(by_id[vid], key=lambda p: p["t"])
        last = pts[-1]
        age = max(0.0, now - last["t"])
        stale = age > STALE_SEC
        trail = [p for p in pts if now - p["t"] <= TRAIL_HOURS * 3600][-TRAIL_MAX:]
        trail_m = sum(haversine_m(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(trail, trail[1:]))
        speed = None
        if len(pts) >= 2 and 0 < last["t"] - pts[-2]["t"] <= SPEED_GAP_MAX_SEC:
            prev = pts[-2]
            speed = haversine_m(prev["lat"], prev["lon"], last["lat"], last["lon"]) / (last["t"] - prev["t"]) * 3.6
        if stale:
            status, label = "stale", "古い位置"
        elif speed is not None and speed >= MOVING_KMH:
            status, label = "moving", "移動中"
        else:
            status, label = "stopped", "停止中"
        out.append({
            "id": vid, "lat": last["lat"], "lon": last["lon"], "num_sat": last["num_sat"],
            "measured_at": datetime.fromtimestamp(last["t"], JST).isoformat(timespec="seconds"),
            "age_sec": round(age), "stale": stale, "status": status, "status_label": label,
            "speed_kmh": None if speed is None else round(speed, 1),
            "trail": [[p["lat"], p["lon"]] for p in trail], "trail_km": round(trail_m / 1000, 2),
        })
    return out


def passed_near(points, lat, lon, radius_m, now):
    """直近 TRAIL_HOURS 時間に、その地点の近く（radius_m 以内）を通った除雪車がいれば、何秒前か。いなければ None。"""
    near_deg = radius_m / 70000.0   # 緯度・経度の差が、これより大きい点は、遠いので、距離を計算しない
    ages = [now - p["t"] for p in points
            if 0 <= now - p["t"] <= TRAIL_HOURS * 3600
            and abs(p["lat"] - lat) <= near_deg and abs(p["lon"] - lon) <= near_deg
            and haversine_m(lat, lon, p["lat"], p["lon"]) <= radius_m]
    return min(ages, default=None)


class PlowStore:
    """kintone から読んだ位置を、覚えておく。読むのは MIN_INTERVAL_SEC に1回まで。"""

    def __init__(self, fetch, min_interval=MIN_INTERVAL_SEC):
        self._fetch = fetch            # レコードのリストを返す関数（失敗は例外）
        self._min_interval = min_interval
        self._lock = threading.Lock()
        self._fetched = None           # 最後に kintone を読みに行った時刻
        self._points, self._skipped, self._error = [], 0, None

    def _refresh(self, now):
        if self._fetched is not None and now - self._fetched < self._min_interval:
            return
        self._fetched = now
        try:
            parsed = [parse_record(r) for r in self._fetch()]
            self._points = [p for p in parsed if p]
            self._skipped = len(parsed) - len(self._points)
            self._error = None
        except Exception as e:   # 画面に、理由を出す（最後に読めた位置は、残す）
            self._error = str(e)

    def snapshot(self, now=None):
        """いまの様子（画面用）。読めなかったときは、最後に読めた位置と、error を返す。"""
        now = time.time() if now is None else now
        with self._lock:
            self._refresh(now)
            return {"configured": True, "error": self._error, "skipped": self._skipped,
                    "stale_after_sec": STALE_SEC, "trail_hours": TRAIL_HOURS,
                    "vehicles": vehicles_from_points(self._points, now)}

    def recent_points(self, now=None):
        """直近 TRAIL_HOURS 時間の位置の点（除雪優先度・ナビの「除雪ずみ」の計算用）。"""
        now = time.time() if now is None else now
        with self._lock:
            self._refresh(now)
            return [p for p in self._points if 0 <= now - p["t"] <= TRAIL_HOURS * 3600]
