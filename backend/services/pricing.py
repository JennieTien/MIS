"""建議售價（Suggested Pricing）。

不是 AI，也不是外部市場行情：只用平台上實際存在的資料與公開的規則計算，每一步都回傳給前端顯示。

1. 基準價：本平台同類商品（已上架／已預訂／已售出）售價中位數，需至少 MIN_SAMPLES 筆；
   不足時改用 Admin 設定的類別參考價；兩者都沒有就不提供建議價（不虛構數字）。
2. 調整：基準價 × 外觀新舊係數 × 使用年限係數（係數為平台預設規則，見下方表格）。
3. 範圍：建議價 ±15%，四捨五入到 10 元。賣家可自行決定最終售價。

賣家有填商品原價時改用另一種算法：原價 × 外觀星等折價（ORIGINAL_CONDITION_FACTOR）× 使用年限折價（ORIGINAL_USAGE_FACTOR），
不使用平台基準價；建議價與範圍上限都不超過原價。
"""
from __future__ import annotations

from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Category, Item, ItemStatus as S

MIN_SAMPLES = 3
CONDITION_FACTOR = {5: 1.15, 4: 1.0, 3: 0.85, 2: 0.65, 1: 0.45}
CONDITION_LABEL = {5: "近全新", 4: "良好", 3: "使用痕跡明顯", 2: "瑕疵較多", 1: "磨損嚴重"}
USAGE_FACTOR = {"lt1": 1.05, "1to2": 1.0, "gt2": 0.9}
USAGE_LABEL = {"lt1": "一年內", "1to2": "1–2 年", "gt2": "2 年以上"}
RANGE = 0.15
# 有填原價時的折價係數。建議價一律以原價為上限（5 星 1.1 × 一年內 0.8 = 0.88，不會超過原價）
ORIGINAL_CONDITION_FACTOR = {5: 1.1, 4: 1.0, 3: 0.8, 2: 0.6, 1: 0.6}
ORIGINAL_USAGE_FACTOR = {"lt1": 0.8, "1to2": 0.65, "gt2": 0.35}


def _round10(v: float) -> int:
    return max(10, int(round(v / 10.0)) * 10)


def base_price(db: Session, cat: Category, exclude_item_id: int | None = None) -> tuple[int | None, str, str | None]:
    """回傳 (基準價, 說明, 來源代碼)。來源：platform_median / admin_reference / None。"""
    q = select(Item.price).where(Item.category_id == cat.id, Item.listing_type == "sell", Item.price > 0,
                                 Item.status.in_([S.AVAILABLE, S.RESERVED, S.SOLD, S.PICKED_UP]))
    if exclude_item_id:
        q = q.where(Item.id != exclude_item_id)
    prices = db.scalars(q).all()
    if len(prices) >= MIN_SAMPLES:
        return int(median(prices)), f"本平台 {len(prices)} 件同類商品售價中位數", "platform_median"
    if cat.reference_price:
        return cat.reference_price, f"管理員設定的「{cat.name}」參考價（平台同類成交資料僅 {len(prices)} 筆，不足 {MIN_SAMPLES} 筆）", "admin_reference"
    return None, f"「{cat.name}」同類商品資料不足（{len(prices)} 筆），管理員也未設定參考價，暫不提供建議價", None


def suggest(db: Session, cat: Category, condition: int | None = None, usage: str | None = None,
            exclude_item_id: int | None = None, original_price: int | None = None) -> dict:
    if original_price:
        return suggest_from_original(original_price, condition, usage)
    base, basis, source = base_price(db, cat, exclude_item_id)
    out = {"price": None, "low": None, "high": None, "base": base, "basis": basis, "source": source,
           "steps": [], "is_ai": False,
           "disclaimer": "規則估算，非 AI、非外部市場行情；僅供參考，售價由賣家自行決定。"}
    if base is None:
        return out
    value = float(base)
    steps = [f"基準價 NT$ {base}：{basis}"]
    if condition in CONDITION_FACTOR:
        f = CONDITION_FACTOR[condition]
        value *= f
        steps.append(f"外觀 {condition} 星（{CONDITION_LABEL[condition]}）× {f:g}")
    else:
        steps.append("外觀尚未評估，不調整")
    if usage in USAGE_FACTOR:
        f = USAGE_FACTOR[usage]
        value *= f
        steps.append(f"使用 {USAGE_LABEL[usage]} × {f:g}")
    else:
        steps.append("使用時間尚未填寫，不調整")
    price = _round10(value)
    out.update(price=price, low=_round10(price * (1 - RANGE)), high=_round10(price * (1 + RANGE)), steps=steps)
    return out


def suggest_from_original(original: int, condition: int | None, usage: str | None) -> dict:
    """賣家有填原價：原價 × 外觀星等折價 × 使用年限折價，四捨五入到 10 元，且不超過原價。"""
    basis = f"賣家填寫的商品原價 NT$ {original}"
    out = {"price": None, "low": None, "high": None, "base": original, "basis": basis, "source": "seller_original",
           "steps": [], "is_ai": False,
           "disclaimer": "依您填寫的原價、外觀自評與使用年限估算，非 AI、非外部市場行情；僅供參考，售價由賣家自行決定。"}
    if usage not in ORIGINAL_USAGE_FACTOR:
        out["basis"] = f"{basis}；請先選擇使用時間，才能計算使用年限折價"
        return out
    steps = [f"原價 NT$ {original}（賣家填寫）"]
    value = float(original)
    if condition in ORIGINAL_CONDITION_FACTOR:
        cf = ORIGINAL_CONDITION_FACTOR[condition]
        value *= cf
        steps.append(f"外觀 {condition} 星（{CONDITION_LABEL[condition]}）× {cf:g}")
    else:
        steps.append("外觀尚未評估，不調整")
    f = ORIGINAL_USAGE_FACTOR[usage]
    value *= f
    steps.append(f"使用 {USAGE_LABEL[usage]} × {f:g}")
    price = min(_round10(value), original)
    out.update(price=price, low=min(_round10(price * (1 - RANGE)), original),
               high=min(_round10(price * (1 + RANGE)), original),
               steps=steps)
    return out
