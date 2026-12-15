"""大型商品判斷與推車租借提醒。

判斷結果不存進商品資料：每次都用商品目前的長寬高與 Admin 最新設定即時計算，
所以管理員修改門檻後，所有商品立刻套用新規則。

公式（兩個條件符合任一即為大型商品；門檻留空＝不使用該條件，比較一律為「超過」＝ 大於）：
  A. max(長, 寬, 高) > max_dimension_threshold_cm
  B. 長 × 寬 × 高   > volume_threshold_cm3
長、寬、高任一缺少時不做判斷（status = unknown），不猜測尺寸、也不認定為大型或小型。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import CartRentalSettings, Item

RENTAL_FIELDS = ("rental_location_name", "rental_location_address", "rental_method", "opening_hours", "rental_notes")


def get_settings(db: Session) -> CartRentalSettings | None:
    return db.get(CartRentalSettings, 1)


def settings_out(s: CartRentalSettings | None) -> dict:
    if not s:
        return {"enabled": False, "max_dimension_threshold_cm": None, "volume_threshold_cm3": None,
                **{f: "" for f in RENTAL_FIELDS}, "updated_at": None, "updated_by": None}
    return {"enabled": s.enabled, "max_dimension_threshold_cm": s.max_dimension_threshold_cm,
            "volume_threshold_cm3": s.volume_threshold_cm3, **{f: getattr(s, f) or "" for f in RENTAL_FIELDS},
            "updated_at": s.updated_at.isoformat() if s.updated_at else None, "updated_by": s.updated_by}


def rental_info(s: CartRentalSettings) -> dict | None:
    """管理員設定的租借資訊；沒有設定地點名稱時回傳 None（前台顯示預設訊息：向宿舍服務台登記借用）。"""
    if not (s.rental_location_name or "").strip():
        return None
    return {f: (getattr(s, f) or "").strip() for f in RENTAL_FIELDS}


def classify(dims: tuple, max_dim: float | None, volume: float | None) -> dict:
    """純計算：dims = (長, 寬, 高)，任一為 None/0 時回傳 unknown。"""
    if any(not d for d in dims):
        return {"status": "unknown", "is_large": None, "reasons": [], "max_side_cm": None, "volume_cm3": None}
    l, w, h = (float(d) for d in dims)
    max_side, vol = max(l, w, h), l * w * h
    reasons = []
    if max_dim and max_side > max_dim:
        reasons.append({"rule": "max_dimension", "value": max_side, "threshold": max_dim})
    if volume and vol > volume:
        reasons.append({"rule": "volume", "value": round(vol, 1), "threshold": volume})
    if not max_dim and not volume:
        return {"status": "no_threshold", "is_large": None, "reasons": [], "max_side_cm": max_side,
                "volume_cm3": round(vol, 1)}
    return {"status": "large" if reasons else "not_large", "is_large": bool(reasons), "reasons": reasons,
            "max_side_cm": max_side, "volume_cm3": round(vol, 1)}


def evaluate(item: Item, s: CartRentalSettings | None) -> dict:
    """給前台的推車提醒資料。show = True 才顯示提醒。"""
    if not s or not s.enabled:
        return {"show": False, "status": "disabled", "is_large": None, "reasons": [], "rental": None}
    r = classify((item.length_cm, item.width_cm, item.height_cm), s.max_dimension_threshold_cm, s.volume_threshold_cm3)
    show = r["status"] == "large"
    return {**r, "show": show, "rental": rental_info(s) if show else None}
