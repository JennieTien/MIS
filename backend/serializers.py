import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import has_role
from .models import (AIAnalysis, DropoffAppointment, Inspection, Item, OpenDaySlot, Reservation, ResStatus, StorageSlot, User)
from .services import payments, qr
from .settings_store import get_setting
from .state_machine import STATUS_LABELS


def dt(v):
    return v.isoformat() if v else None


def slot_out(s: StorageSlot | None, full: bool = True) -> dict | None:
    if not s:
        return None
    return {"id": s.id, "zone": s.zone, "area": s.area, "code": s.code if full else None}


def photo_url(path: str) -> str:
    return f"/uploads/{path}"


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


def item_out(db: Session, item: Item, viewer: User | None = None, detail: bool = False) -> dict:
    full = can_see_full_location(db, item, viewer)
    photos = [{"id": p.id, "url": photo_url(p.path), "kind": p.kind} for p in item.photos]
    d = {
        "id": item.id, "title": item.title, "listing_type": item.listing_type, "price": item.price,
        "status": item.status, "status_label": STATUS_LABELS.get(item.status, item.status),
        "category": {"id": item.category.id, "name": item.category.name, "slug": item.category.slug,
                     "is_electric": item.category.is_electric} if item.category else None,
        "dims": {"length": item.length_cm, "width": item.width_cm, "height": item.height_cm, "source": item.dims_source},
        "seller_condition": item.seller_condition, "grade": item.grade, "function_test": function_test_label(item),
        "cover": next((p["url"] for p in photos if p["kind"] == "photo"), None),
        "location": slot_out(item.storage_slot, full),
        "is_owner": bool(viewer and viewer.id == item.seller_id),
        "created_at": dt(item.created_at), "stored_at": dt(item.stored_at),
    }
    if viewer and has_role(viewer, "staff") and item.status == "pending_inspection":
        d["ai_reference"] = ai_reference(db, item)
    if detail:
        d.update({
            "brand": item.brand, "model_number": item.model_number,
            "photos": photos, "description": item.description, "description_source": item.description_source,
            "description_confirmed": item.description_confirmed,
            "usage_period": item.usage_period, "has_manual": item.has_manual, "accessories": item.accessories,
            "function_status": item.function_status, "defects_note": item.defects_note,
            "planned_location": slot_out(item.planned_slot, full),
        })
        ins = db.scalar(select(Inspection).where(Inspection.item_id == item.id).order_by(Inspection.id.desc()))
        if ins and (full or ins.result == "pass"):
            d["inspection"] = inspection_out(ins, include_notes=bool(viewer and (viewer.id == item.seller_id or has_role(viewer, "staff"))))
    return d


def ai_reference(db: Session, item: Item) -> dict:
    """給工作人員品管時參考：賣家最後一次 AI 分析與 AR 原始量測值（皆非最終結果）。"""
    out = {"vision": None, "ar": None}
    for kind in ("vision", "ar"):
        a = db.scalar(select(AIAnalysis).where(AIAnalysis.item_id == item.id, AIAnalysis.kind == kind)
                      .order_by(AIAnalysis.id.desc()))
        if not a:
            continue
        data = json.loads(a.result_json)
        if kind == "vision":
            data = {k: data.get(k) for k in ("product_name", "brand", "model_number", "condition_grade",
                                             "defects", "recommend_donation")}
        out[kind] = {"provider": a.provider, "is_demo": a.is_demo, "created_at": dt(a.created_at), **data}
    return out


def inspection_out(ins: Inspection, include_notes: bool = True) -> dict:
    return {"id": ins.id, "result": ins.result, "grade": ins.grade, "function_test": ins.function_test,
            "dims": {"length": ins.length_cm, "width": ins.width_cm, "height": ins.height_cm},
            "test_notes": ins.test_notes if include_notes else "", "notes": ins.notes if include_notes else "",
            "suggestion": ins.suggestion, "photos_match": ins.photos_match,
            "staff": ins.staff.name if include_notes and ins.staff else None, "created_at": dt(ins.created_at)}


def dropoff_slot_out(s) -> dict:
    return {"id": s.id, "dorm_area": s.dorm_area, "date": s.date.isoformat(), "start": s.start_time,
            "end": s.end_time, "capacity": s.capacity, "location": s.location}


def openday_slot_out(s: OpenDaySlot | None) -> dict | None:
    if not s:
        return None
    return {"id": s.id, "date": s.date.isoformat(), "start": s.start_time, "end": s.end_time,
            "capacity": s.capacity, "location": s.location}


def appointment_out(db: Session, a: DropoffAppointment | None, with_qr: bool = True) -> dict | None:
    if not a:
        return None
    d = {"id": a.id, "status": a.status, "slot": dropoff_slot_out(a.slot), "checked_in_at": dt(a.checked_in_at)}
    if with_qr:
        d["qr"] = qr.out(qr.active_for(db, "dropoff", a.id), a.item_id)
    return d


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
