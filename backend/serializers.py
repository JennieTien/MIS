import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager, joinedload, selectinload

from .auth import has_role
from .models import AIAnalysis, Inspection, Item, OpenDaySlot, Reservation, ResStatus, StorageSlot, User
from .services import large_item, payments, qr
from .settings_store import get_setting
from .state_machine import STATUS_LABELS, STOCK_LABELS, stock_state


def dt(v):
    return v.isoformat() if v else None


def slot_out(s: StorageSlot | None, full: bool = True) -> dict | None:
    if not s:
        return None
    return {"id": s.id, "zone": s.zone, "area": s.area, "code": s.code if full else None}


def photo_url(path: str) -> str:
    from .storage import get_storage
    return get_storage().public_url(path)


def can_see_full_location(db: Session, item: Item, viewer: User | None) -> bool:
    if viewer and (viewer.id == item.seller_id or has_role(viewer, "staff")):
        return True
    if viewer and db.scalar(select(Reservation.id).where(Reservation.item_id == item.id, Reservation.buyer_id == viewer.id,
                                                         Reservation.status.in_(ResStatus.OPEN))):
        return True
    return bool(get_setting(db, "show_full_location", False))


def function_test_label(item: Item) -> str:
    if not item.is_electric:
        return "not_applicable"
    return item.function_test or "not_tested"


def _stock(db: Session, item: Item) -> str:
    # 常見狀態直接對應，避免清單頁大量查詢；只有 Reserved 需要查庫存紀錄
    simple = {"listed": "not_received", "stored": "stored_pending_qc", "available": "in_stock"}
    if item.status in simple:
        return simple[item.status]
    if item.status == "reserved":
        return stock_state(db, item)
    return "none"


def items_out(db: Session, items: list[Item], viewer: User | None = None) -> list[dict]:
    """清單版 item_out：一次決定所有商品能否看完整儲位，避免每件商品各查一次資料庫。
    呼叫端應先用 list_load_options() 預先載入照片、分類與儲位。"""
    if not items:
        return []
    public_full = bool(get_setting(db, "show_full_location", False))
    reserved_ids: set[int] = set()
    if viewer and not public_full and not has_role(viewer, "staff"):
        reserved_ids = set(db.scalars(select(Reservation.item_id).where(
            Reservation.item_id.in_([i.id for i in items]), Reservation.buyer_id == viewer.id,
            Reservation.status.in_(ResStatus.OPEN))))

    def full(item: Item) -> bool:
        if public_full or item.id in reserved_ids:
            return True
        return bool(viewer and (viewer.id == item.seller_id or has_role(viewer, "staff")))

    ai_analyses = None
    if viewer and has_role(viewer, "staff"):
        ai_analyses = latest_ai_analyses(db, [i.id for i in items if i.status in AI_REFERENCE_STATUSES])
    return [item_out(db, i, viewer, full=full(i), ai_analyses=ai_analyses) for i in items]


def list_load_options(category_joined: bool = False) -> list:
    """清單頁一次載入商品的照片、分類與儲位（原本每件商品要多查 2 到 3 次）。"""
    return [contains_eager(Item.category) if category_joined else joinedload(Item.category),
            joinedload(Item.storage_slot), selectinload(Item.photos)]


AI_REFERENCE_STATUSES = ("listed", "stored")


def item_out(db: Session, item: Item, viewer: User | None = None, detail: bool = False,
             full: bool | None = None, ai_analyses: dict | None = None) -> dict:
    if full is None:
        full = can_see_full_location(db, item, viewer)
    stock = _stock(db, item)
    photos = [{"id": p.id, "url": photo_url(p.path), "kind": p.kind} for p in item.photos]
    d = {
        "id": item.id, "title": item.title, "listing_type": item.listing_type, "price": item.price,
        "status": item.status, "status_label": STATUS_LABELS.get(item.status, item.status),
        "category": {"id": item.category.id, "name": item.category.name, "slug": item.category.slug,
                     "is_electric": item.category.is_electric} if item.category else None,
        "dims": {"length": item.length_cm, "width": item.width_cm, "height": item.height_cm, "source": item.dims_source,
                 "method": item.measurement_method, "status": item.measurement_status,
                 "measured_at": item.measured_at.isoformat() if item.measured_at else None},
        "seller_condition": item.seller_condition, "grade": item.grade, "function_test": function_test_label(item),
        "cover": next((p["url"] for p in photos if p["kind"] == "photo"), None),
        "location": slot_out(item.storage_slot, full),
        "is_owner": bool(viewer and viewer.id == item.seller_id),
        # 庫存狀態與商品狀態分開：審核通過（listed）可以預訂，但不代表已入庫
        "stock_state": stock, "stock_label": STOCK_LABELS.get(stock, ""),
        "created_at": dt(item.created_at), "listed_at": dt(item.listed_at), "stored_at": dt(item.stored_at),
    }
    if viewer and has_role(viewer, "staff") and item.status in AI_REFERENCE_STATUSES:
        d["ai_reference"] = ai_reference(db, item, ai_analyses)
    if detail:
        d.update({
            "brand": item.brand, "model_number": item.model_number,
            "photos": photos, "description": item.description, "description_source": item.description_source,
            "description_confirmed": item.description_confirmed, "description_type": item.description_type,
            "usage_period": item.usage_period, "has_manual": item.has_manual, "accessories": item.accessories,
            "function_status": item.function_status, "defects_note": item.defects_note,
        })
        if viewer and (viewer.id == item.seller_id or has_role(viewer, "staff")):
            # 兩則草稿只給賣家本人與工作人員；買家只看得到賣家最後確認公開的 description
            d.update({"original_price": item.original_price,  # 賣家自填，只用於建議價，不公開給買家
                      "general_description": item.general_description,
                      "marketing_description": item.marketing_description,
                      "marketing_description_source": item.marketing_description_source,
                      "marketing_description_updated_at": dt(item.marketing_description_updated_at)})
        # 大型商品推車提醒：依目前尺寸與 Admin 最新設定即時計算，不存進商品資料
        d["cart_reminder"] = large_item.evaluate(item, large_item.get_settings(db))
        ins = db.scalar(select(Inspection).where(Inspection.item_id == item.id).order_by(Inspection.id.desc()))
        if ins and (full or ins.result == "pass"):
            d["inspection"] = inspection_out(ins, include_notes=bool(viewer and (viewer.id == item.seller_id or has_role(viewer, "staff"))))
    return d


_AI_KINDS = ("vision", "ar", "photo_measure")


def latest_ai_analyses(db: Session, item_ids: list[int]) -> dict[tuple[int, str], AIAnalysis]:
    """多件商品各類 AI 分析的最新一筆，一次查出：{(item_id, kind): AIAnalysis}。"""
    if not item_ids:
        return {}
    latest = (select(func.max(AIAnalysis.id)).where(AIAnalysis.item_id.in_(item_ids), AIAnalysis.kind.in_(_AI_KINDS))
              .group_by(AIAnalysis.item_id, AIAnalysis.kind))
    return {(a.item_id, a.kind): a for a in db.scalars(select(AIAnalysis).where(AIAnalysis.id.in_(latest)))}


def ai_reference(db: Session, item: Item, analyses: dict[tuple[int, str], AIAnalysis] | None = None) -> dict:
    """給工作人員品管時參考：賣家最後一次 AI 分析與 AR 原始量測值（皆非最終結果）。"""
    if analyses is None:
        analyses = latest_ai_analyses(db, [item.id])
    out = {"vision": None, "ar": None, "photo": None}
    for kind in _AI_KINDS:
        a = analyses.get((item.id, kind))
        if not a:
            continue
        data = json.loads(a.result_json)
        if kind == "vision":
            data = {k: data.get(k) for k in ("product_name", "brand", "model_number", "condition_grade",
                                             "defects", "recommend_donation")}
        if kind == "photo_measure":  # 測量照片走需要登入的 API（非公開網址）
            for p in data.get("photos", []):
                p["url"] = f"/api/seller/items/{item.id}/measure-photos/{p['file']}"
            kind = "photo"
        out[kind] = {"provider": a.provider, "is_demo": a.is_demo, "created_at": dt(a.created_at), **data}
    return out


def inspection_out(ins: Inspection, include_notes: bool = True) -> dict:
    return {"id": ins.id, "result": ins.result, "grade": ins.grade, "function_test": ins.function_test,
            "dims": {"length": ins.length_cm, "width": ins.width_cm, "height": ins.height_cm},
            "test_notes": ins.test_notes if include_notes else "", "notes": ins.notes if include_notes else "",
            "suggestion": ins.suggestion, "photos_match": ins.photos_match,
            "staff": ins.staff.name if include_notes and ins.staff else None, "created_at": dt(ins.created_at)}


def openday_slot_out(s: OpenDaySlot | None) -> dict | None:
    if not s:
        return None
    return {"id": s.id, "date": s.date.isoformat(), "start": s.start_time, "end": s.end_time,
            "capacity": s.capacity, "location": s.location}


RES_LABELS = {"active": "待取貨", "handed_over": "已交付・待確認收貨", "completed": "已完成",
              "cancelled": "已取消", "no_show": "未取貨・已釋出"}


def reservation_out(db: Session, r: Reservation, viewer: User | None, with_qr: bool = False) -> dict:
    d = {"id": r.id, "status": r.status, "status_label": RES_LABELS.get(r.status, r.status), "channel": r.channel,
         "item": item_out(db, r.item, viewer), "pickup_slot": openday_slot_out(r.pickup_slot),
         "buyer": {"id": r.buyer.id, "name": r.buyer.name, "email": r.buyer.email},
         "created_at": dt(r.created_at), "handed_over_at": dt(r.handed_over_at), "completed_at": dt(r.completed_at),
         "cancel_reason": r.cancel_reason, "payment": payments.summary(db, r)}
    if with_qr:
        d["qr"] = qr.out(qr.active_for(db, "pickup", r.id), r.item_id)
    return d
