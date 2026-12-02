"""snow_data.py の試験（通信しない）。使い方: python test_snow_data.py

気象庁のデータの形は、実データではなく、作った見本で確かめている。
積雪の季節になったら、実データでも確かめること（実装メモ.md）。
"""
import snow_data
from snow_data import parse_amedas, danger_points, snow_score_from_depth

TABLE = {
    "A1": {"lat": [43, 30.0], "lon": [141, 30.0], "kjName": "例1"},
    "A2": {"lat": [36, 45.0], "lon": [137, 15.0], "kjName": "例2"},
    "A3": {"lat": [35, 0.0], "lon": [135, 0.0], "kjName": "例3"},
    "A4": {"lat": [40, 0.0], "lon": [140, 0.0], "kjName": "例4"},
}


def test_parse():
    data = {
        "A1": {"snow": [35, 0], "temp": [-2.0, 0]},     # 積雪35cm（品質: 正常）
        "A2": {"snow": [0, 0]},                         # 0cm（観測された0）
        "A3": {"temp": [5.0, 0]},                       # 積雪の観測なし → 使わない
        "A4": {"snow": [12, 5]},                        # 品質が正常でない → 使わない
        "ZZ": {"snow": [10, 0]},                        # 観測所表に無い → 使わない
        "A5": {"snow": [None, 0]},                      # 欠測 → 使わない
    }
    table = dict(TABLE, A5={"lat": [39, 0.0], "lon": [139, 0.0]})
    got = parse_amedas(table, data)
    ids = sorted(s[3] for s in got)
    assert ids == ["A1", "A2"], ids
    a1 = [s for s in got if s[3] == "A1"][0]
    assert abs(a1[1] - 43.5) < 1e-9 and abs(a1[0] - 141.5) < 1e-9 and a1[2] == 35.0   # 度分→度
    print("OK parse_amedas（積雪あり・0cm・欠測・品質不良・表に無い）")


def test_none_means_no_data_not_safe():
    # 積雪の観測が1つも無いとき、「0cm＝安全」とは扱わず、エラーにする
    saved = snow_data.load_jma_latest
    snow_data.load_jma_latest = lambda: ([], "2026-11-11T23:10:00+09:00")
    try:
        snow_data.get_snow("jma")
    except RuntimeError as e:
        assert "データなし" in str(e) and "「安全」という意味では、ありません" in str(e)
        print("OK 積雪の観測が無いときは、データなし（安全とは扱わない）")
    else:
        raise AssertionError("エラーになるはず")
    finally:
        snow_data.load_jma_latest = saved


def test_get_snow_and_points():
    saved = snow_data.load_jma_latest
    snow_data.load_jma_latest = lambda: ([(137.25, 36.75, 20.0, "A2"), (141.5, 43.5, 60.0, "A1")], "2026-12-20T09:00:00+09:00")
    try:
        r = snow_data.get_snow("jma")
    finally:
        snow_data.load_jma_latest = saved
    assert r["source"] == "jma" and "気象庁" in r["attribution"] and "加工して作成" in r["attribution"]
    pts = {p["id"]: p for p in danger_points(r["stations"])}
    assert pts["A2"]["snow_score"] == 60.0 and pts["A2"]["danger"] == 40.0    # 20cm → 除雪度60 → 危険度40
    assert pts["A1"]["snow_score"] == 0.0 and pts["A1"]["danger"] == 100.0    # 50cm以上 → 除雪度0
    print("OK get_snow・danger_points（出典つき、換算）")


def test_bad_source():
    try:
        snow_data.get_snow("xxx")
    except ValueError:
        print("OK 知らない取得先は、エラー")
    else:
        raise AssertionError


def test_score():
    assert snow_score_from_depth(0) == 100.0 and snow_score_from_depth(25) == 50.0 and snow_score_from_depth(80) == 0.0
    print("OK 除雪度の換算（0cm→100、25cm→50、50cm以上→0）")


if __name__ == "__main__":
    test_parse()
    test_none_means_no_data_not_safe()
    test_get_snow_and_points()
    test_bad_source()
    test_score()
    print("すべてOK")
