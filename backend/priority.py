"""除雪優先度（除雪業者向け）。危険度が高く、まだ除雪車が通っていない所から、先に除雪する。通信は、しない。

除雪優先度（0〜100）= 危険度 × 係数
  係数: 直近3時間に、除雪車が、観測所から半径 1.5km 以内を通った → 0.4（除雪ずみ）
        通っていない                                              → 1.0
3段階: 70以上 = すぐ ／ 40以上70未満 = 次に ／ 40未満 = あとで

除雪業者には、除雪車にGPSを付けてもらう。その位置（kintone）が、この計算と、Pro・Max のナビに使われる。
半径と係数は、チームで決めた仮の値。観測所は「点」なので、道の1本ずつの優先度では、ない。
"""
import judge
import plow

PLOWED_RADIUS_M = 1500
PLOWED_FACTOR = 0.4
PRIORITY_LABEL = {"high": "すぐ", "mid": "次に", "low": "あとで"}


def prioritize(judged, plow_points, now):
    """判定ずみの観測所に、除雪優先度を付けて、高い順に返す。plow_points は、直近の除雪車の位置。"""
    out = []
    for s in judged:
        ago = plow.passed_near(plow_points, s["lat"], s["lon"], PLOWED_RADIUS_M, now)
        value = round(s["danger"] * (PLOWED_FACTOR if ago is not None else 1.0), 1)
        level = judge.level_of(value)
        out.append({**s, "priority": value, "priority_level": level, "priority_label": PRIORITY_LABEL[level],
                    "plowed": ago is not None, "plowed_min_ago": None if ago is None else round(ago / 60)})
    return sorted(out, key=lambda s: (-s["priority"], -s["snow_depth_cm"], s["id"]))
