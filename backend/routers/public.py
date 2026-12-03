from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..auth import get_current_user, get_current_user_optional, has_role
from ..database import get_db
from ..models import (Category, Item, ItemStatus as S, Notification, OpenDaySlot, User)
from ..serializers import dt, item_out, openday_slot_out
from ..settings_store import all_settings

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    s = all_settings(db)
    counts = dict(db.execute(select(Item.status, func.count()).group_by(Item.status)).all())
    slots = db.scalars(select(OpenDaySlot).order_by(OpenDaySlot.date, OpenDaySlot.start_time)).all()
    return {
        "move_out_date": s["move_out_date"], "semester_start_date": s["semester_start_date"],
        "listing_deadline": s["listing_deadline"], "reservation_limit": s["reservation_limit"],
        "open_day": {"name": s["open_day_name"], "location": s["open_day_location"],
                     "slots": [openday_slot_out(x) for x in slots]},
        "no_show_rule": s["no_show_rule"],
        "warehouse": {"in_stock": sum(counts.get(k, 0) for k in S.IN_WAREHOUSE),
                      "available": counts.get(S.AVAILABLE, 0), "reserved": counts.get(S.RESERVED, 0),
                      "completed": counts.get(S.SOLD, 0) + counts.get(S.PICKED_UP, 0)},
    }


@router.get("/categories")
def categories(db: Session = Depends(get_db)):
    rows = db.scalars(select(Category).where(Category.active == True).order_by(Category.sort)).all()  # noqa: E712
    return [{"id": c.id, "name": c.name, "slug": c.slug, "is_electric": c.is_electric, "section": c.section,
             "reference_price": c.reference_price} for c in rows]


@router.get("/items")
def list_items(q: Optional[str] = None, category: Optional[str] = None, section: Optional[str] = None, grade: Optional[str] = None,
               listing_type: Optional[str] = None, min_price: Optional[int] = None, max_price: Optional[int] = None,
               status: Optional[str] = "available", function_test: Optional[str] = None,
               max_length: Optional[float] = None, max_width: Optional[float] = None, max_height: Optional[float] = None,
               sort: str = "new", db: Session = Depends(get_db), viewer: User | None = Depends(get_current_user_optional)):
    stmt = select(Item).join(Category, isouter=True)
    statuses = [x for x in (status or "available").split(",") if x in S.PUBLIC] or [S.AVAILABLE]
    stmt = stmt.where(Item.status.in_(statuses))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Item.title.like(like), Item.description.like(like)))
    if category:
        stmt = stmt.where(Category.slug.in_(category.split(",")))
    if section:
        stmt = stmt.where(Category.section == section)
    if grade:
        stmt = stmt.where(Item.grade.in_(grade.split(",")))
    if listing_type in ("sell", "donate"):
        stmt = stmt.where(Item.listing_type == listing_type)
    if min_price is not None:
        stmt = stmt.where(Item.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(Item.price <= max_price)
    if function_test:
        stmt = stmt.where(Item.function_test == function_test, Category.is_electric == True)  # noqa: E712
    for col, val in ((Item.length_cm, max_length), (Item.width_cm, max_width), (Item.height_cm, max_height)):
        if val is not None:
            stmt = stmt.where(col <= val)
    order = {"new": Item.stored_at.desc(), "price_asc": Item.price.asc(), "price_desc": Item.price.desc()}.get(sort, Item.id.desc())
    items = db.scalars(stmt.order_by(order, Item.id.desc()).limit(200)).all()
    return [item_out(db, i, viewer) for i in items]


@router.get("/items/{item_id}")
def get_item(item_id: int, db: Session = Depends(get_db), viewer: User | None = Depends(get_current_user_optional)):
    item = db.get(Item, item_id)
    if not item:
        raise HTTPException(404, "找不到商品")
    if item.status not in S.PUBLIC and not (viewer and (viewer.id == item.seller_id or has_role(viewer, "staff"))):
        raise HTTPException(404, "找不到商品")
    return item_out(db, item, viewer, detail=True)


@router.get("/notifications")
def notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).where(or_(Notification.user_id == user.id, Notification.user_id.is_(None)))
                      .order_by(Notification.id.desc()).limit(50)).all()
    return [{"id": n.id, "title": n.title, "body": n.body, "read": n.read, "broadcast": n.user_id is None,
             "created_at": dt(n.created_at)} for n in rows]


@router.post("/notifications/read")
def mark_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    for n in db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.read == False)):  # noqa: E712
        n.read = True
    db.commit()
    return {"ok": True}


@router.get("/openday/slots")
def openday_slots(db: Session = Depends(get_db)):
    slots = db.scalars(select(OpenDaySlot).order_by(OpenDaySlot.date, OpenDaySlot.start_time)).all()
    from ..models import Reservation, ResStatus
    used = dict(db.execute(select(Reservation.pickup_slot_id, func.count()).where(Reservation.status.in_(ResStatus.OPEN))
                           .group_by(Reservation.pickup_slot_id)).all())
    return [{**openday_slot_out(s), "booked": used.get(s.id, 0)} for s in slots]
