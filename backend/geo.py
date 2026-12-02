"""地図の計算（2点の間の距離）。通信は、しない。"""
import math


def haversine_m(lat1, lon1, lat2, lon2):
    """2点（緯度・経度）の間の距離（m）。"""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
