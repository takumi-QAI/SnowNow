"""観測値から、危険度（目安）を計算して、判定する（データ処理・分析・判定）。通信は、しない。

危険度（0〜100）= 積雪の点 ＋ 降雪の点 ＋ 凍結の点
  積雪の点（最大60）: 積雪深 cm × 1.2          … 50cm で 60点
  降雪の点（最大25）: 直近6時間の降雪 cm × 2.5  … 10cm で 25点
  凍結の点（最大15）: 積雪があり、気温が 0℃以下なら 15、2℃以下なら 7

3段階: 40未満 = 低い ／ 40以上70未満 = 中 ／ 70以上 = 高い
急増  : 1時間で 3cm 以上、または、6時間で 10cm 以上、雪が増えた観測所

係数としきい値は、チームで決めた仮の値（実際の事故や通行止めのデータで、確かめたものではない）。
観測値からの目安であり、気象庁の警報・注意報では、ない。
値が無い項目（None）は、点を足さず、missing に名前を入れる（「安全」とは、みなさない）。
"""

DEPTH_PT_PER_CM, DEPTH_PT_MAX = 1.2, 60.0
FALL_PT_PER_CM, FALL_PT_MAX = 2.5, 25.0
FREEZE_PT_BELOW_0, FREEZE_PT_BELOW_2 = 15.0, 7.0
LEVEL_MID, LEVEL_HIGH = 40.0, 70.0
SURGE_1H_CM, SURGE_6H_CM = 3.0, 10.0
RANKING_SIZE = 10

LEVEL_LABEL = {"low": "低い", "mid": "中", "high": "高い"}
_LEVEL_ORDER = {"low": 0, "mid": 1, "high": 2}


def level_of(danger):
    """危険度（0〜100）を、3段階にする。"""
    if danger >= LEVEL_HIGH:
        return "high"
    return "mid" if danger >= LEVEL_MID else "low"


def judge(depth_cm, snow6h_cm=None, temp_c=None, snow1h_cm=None):
    """1つの観測所の観測値から、危険度と、その理由を返す。"""
    reasons, missing = [], []

    depth_pt = min(DEPTH_PT_MAX, max(0.0, depth_cm) * DEPTH_PT_PER_CM)
    reasons.append("積雪 %gcm（+%g）" % (depth_cm, round(depth_pt, 1)))

    fall_pt = 0.0
    if snow6h_cm is None:
        missing.append("6時間の降雪")
    else:
        fall_pt = min(FALL_PT_MAX, max(0.0, snow6h_cm) * FALL_PT_PER_CM)
        if fall_pt:
            reasons.append("6時間で %gcm 降った（+%g）" % (snow6h_cm, round(fall_pt, 1)))

    freeze_pt = 0.0
    if temp_c is None:
        missing.append("気温")
    elif depth_cm > 0 and temp_c <= 2.0:
        freeze_pt = FREEZE_PT_BELOW_0 if temp_c <= 0.0 else FREEZE_PT_BELOW_2
        reasons.append("気温 %g℃で、凍りやすい（+%g）" % (temp_c, freeze_pt))

    danger = round(min(100.0, depth_pt + fall_pt + freeze_pt), 1)
    surge = bool((snow1h_cm is not None and snow1h_cm >= SURGE_1H_CM)
                 or (snow6h_cm is not None and snow6h_cm >= SURGE_6H_CM))
    level = level_of(danger)
    return {"danger": danger, "level": level, "level_label": LEVEL_LABEL[level],
            "surge": surge, "freeze": freeze_pt >= FREEZE_PT_BELOW_0,
            "reasons": reasons, "missing": missing}


def judge_stations(stations):
    """観測所のリストに、判定の結果を付けて返す（元のリストは、変えない）。"""
    out = []
    for s in stations:
        j = judge(s["snow_depth_cm"], s.get("snow6h_cm"), s.get("temp_c"), s.get("snow1h_cm"))
        out.append({**s, **j})
    return out


def _pick(stations, key, best):
    """key の値がある観測所のうち、一番大きい（小さい）ものを、{"value","id","name"} で返す。無ければ None。"""
    have = [s for s in stations if s.get(key) is not None]
    if not have:
        return None
    s = best(have, key=lambda x: x[key])
    return {"value": s[key], "id": s["id"], "name": s["name"]}


def overview(judged):
    """判定ずみの観測所のリストから、地域のまとめを作る。地域の状態は、一番高い段階。"""
    counts = {"high": 0, "mid": 0, "low": 0}
    for s in judged:
        counts[s["level"]] += 1
    level = max((s["level"] for s in judged), key=_LEVEL_ORDER.get, default=None)
    return {
        "station_count": len(judged),
        "snowy_count": sum(1 for s in judged if s["snow_depth_cm"] > 0),
        "level": level,
        "level_label": LEVEL_LABEL.get(level, "データなし"),
        "counts": counts,
        "max_depth": _pick(judged, "snow_depth_cm", max),
        "max_snow6h": _pick(judged, "snow6h_cm", max),
        "min_temp": _pick(judged, "temp_c", min),
        "surge_count": sum(1 for s in judged if s["surge"]),
        "freeze_count": sum(1 for s in judged if s["freeze"]),
    }


def ranking(judged, size=RANKING_SIZE):
    """積雪の深い順に、上位の観測所（積雪が 0cm の所は、入れない）。"""
    snowy = [s for s in judged if s["snow_depth_cm"] > 0]
    return sorted(snowy, key=lambda s: (-s["snow_depth_cm"], -s["danger"], s["id"]))[:size]
