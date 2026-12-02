"""料金プラン（無料・Pro・Max）ごとの、ナビの違い。ここを変えると、API と画面の両方が変わる。

  無料 … 一般ユーザー。積雪安全マップと、出発地 → 目的地のナビ
  Pro  … 企業（1台ごとの料金）。主に使ってもらうプラン。経由地・除雪ずみの道・自動更新など
  Max  … 企業（運行管理）。Pro の全部 ＋ 全車両の一覧・CSV・より短い自動更新

デモのため、ログインや支払いは、まだ無い（プランは、画面で自由に切り替えられる）。
料金の金額は、チームで、これから決める。
"""

PLANS = {
    "free": {
        "id": "free", "label": "無料", "audience": "一般ユーザー", "price": "無料", "recommended": False,
        "max_stops": 2,            # 出発地と目的地だけ
        "plowed_roads": False,     # 除雪車が通った道（除雪ずみ）を、危険度に反映するか
        "arrival_notes": False,    # 到着地・経由地の近くの様子（「着くときは、気を付けて」）を出すか
        "auto_refresh_min": None,  # 自動更新の間隔（分）。None は、手動だけ
        "vehicles": 1,             # ルートを登録できる車両の数
        "fleet_view": False,       # 全車両の一覧
        "export_csv": False,       # 区間の表を、CSVで保存
        "features": ["出発地 → 目的地の道を、比べる", "危険度で色分け・おすすめの道", "雪はどこから（積雪のある区間）"],
    },
    "pro": {
        "id": "pro", "label": "Pro", "audience": "企業・1台ごと", "price": "1台ごとの料金", "recommended": True,
        "max_stops": 8,
        "plowed_roads": True,
        "arrival_notes": True,
        "auto_refresh_min": 10,
        "vehicles": 10,
        "fleet_view": False,
        "export_csv": False,
        "features": ["無料の全部", "経由地を6か所まで登録・区間ごとの危険度", "除雪車が通った道（除雪ずみ）を反映",
                     "到着地の様子の一言・到着予定を送る", "10分ごとに自動更新", "車両ごとにルートを登録"],
    },
    "max": {
        "id": "max", "label": "Max", "audience": "企業・運行管理", "price": "1台ごとの料金（上位）", "recommended": False,
        "max_stops": 8,
        "plowed_roads": True,
        "arrival_notes": True,
        "auto_refresh_min": 5,
        "vehicles": 10,
        "fleet_view": True,
        "export_csv": True,
        "features": ["Pro の全部", "全車両の危険度を、1つの表で見る", "区間の表を、CSVで保存（運行の記録用）", "5分ごとに自動更新"],
    },
}
DEFAULT_PLAN = "free"


def get_plan(plan_id):
    """プランの設定を返す。知らない名前なら ValueError。"""
    if plan_id not in PLANS:
        raise ValueError("plan は %s のどれかです" % "・".join(PLANS))
    return PLANS[plan_id]


def check_stops(plan, stops):
    """そのプランで使える地点の数か、確かめる。超えていたら ValueError。"""
    if len(stops) > plan["max_stops"]:
        if plan["max_stops"] == 2:
            raise ValueError("経由地の登録は、Pro プランで使えます（無料プランは、出発地と目的地だけ）")
        raise ValueError("地点は、%dか所までです" % plan["max_stops"])
