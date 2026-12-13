from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, literal, or_, select, union_all
from sqlalchemy.orm import Session

from ..auth import get_current_user, get_current_user_optional, has_role
from ..database import get_db
from ..models import (Category, Item, ItemStatus as S, Notification, OpenDaySlot, Reservation, ResStatus, User,
                      WarehouseInventory)
from ..serializers import dt, item_out, items_out, list_load_options, openday_slot_out, reservation_out
from ..services import timeslots, payments
from ..settings_store import all_settings

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    s = all_settings(db)
    # 商品各狀態件數與實際在庫件數合併成一次查詢（Vercel 上每次查詢都要等一趟資料庫來回）
    stock_q = (select(literal(_IN_STOCK_KEY).label("k"), func.count().label("n")).select_from(WarehouseInventory)
               .where(WarehouseInventory.status == "in_stock"))
    status_q = select(Item.status.label("k"), func.count().label("n")).group_by(Item.status)
    counts = dict(db.execute(union_all(stock_q, status_q)).all())
    stocked = counts.pop(_IN_STOCK_KEY, 0)
    slots = db.scalars(select(OpenDaySlot).order_by(OpenDaySlot.date, OpenDaySlot.start_time)).all()
    return {
        "move_out_date": s["move_out_date"], "semester_start_date": s["semester_start_date"],
        "listing_deadline": s["listing_deadline"], "reservation_limit": s["reservation_limit"],
        "open_day": {"name": s["open_day_name"], "location": s["open_day_location"],
                     "slots": [openday_slot_out(x) for x in slots]},
        "no_show_rule": s["no_show_rule"],
        # in_stock：實際在倉庫中的件數（庫存紀錄）；available：目前可以預訂的件數（含審核通過、尚未入庫）
        "warehouse": {"in_stock": stocked,
                      "available": sum(counts.get(k, 0) for k in S.RESERVABLE), "reserved": counts.get(S.RESERVED, 0),
                      "awaiting_checkin": counts.get(S.LISTED, 0),
                      "completed": counts.get(S.SOLD, 0) + counts.get(S.PICKED_UP, 0)},
    }


_IN_STOCK_KEY = "__in_stock__"


def _in_stock_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(WarehouseInventory)
                     .where(WarehouseInventory.status == "in_stock")) or 0


@router.get("/categories")
def categories(db: Session = Depends(get_db)):
    rows = db.scalars(select(Category).where(Category.active == True).order_by(Category.sort)).all()  # noqa: E712
    return [{"id": c.id, "name": c.name, "slug": c.slug, "is_electric": c.is_electric, "section": c.section,
             "reference_price": c.reference_price} for c in rows]


@router.get("/items")
def list_items(q: Optional[str] = None, category: Optional[str] = None, section: Optional[str] = None, grade: Optional[str] = None,
               listing_type: Optional[str] = None, min_price: Optional[int] = None, max_price: Optional[int] = None,
               status: Optional[str] = None, function_test: Optional[str] = None,
               max_length: Optional[float] = None, max_width: Optional[float] = None, max_height: Optional[float] = None,
               sort: str = "new", db: Session = Depends(get_db), viewer: User | None = Depends(get_current_user_optional)):
    stmt = select(Item).join(Category, isouter=True)
    # 只會列出公開狀態；Pending Review／Revision Requested／Review Rejected／草稿永遠不會出現在 Marketplace
    statuses = [x for x in (status or "").split(",") if x in S.PUBLIC] or sorted(S.RESERVABLE)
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
    order = {"new": func.coalesce(Item.listed_at, Item.stored_at, Item.created_at).desc(), "price_asc": Item.price.asc(), "price_desc": Item.price.desc()}.get(sort, Item.id.desc())
    items = db.scalars(stmt.options(*list_load_options(category_joined=True))
                       .order_by(order, Item.id.desc()).limit(200)).unique().all()
    return items_out(db, items, viewer)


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


def _slots_with_usage(db: Session) -> list[dict]:
    slots = db.scalars(select(OpenDaySlot).order_by(OpenDaySlot.date, OpenDaySlot.start_time)).all()
    used = dict(db.execute(select(Reservation.pickup_slot_id, func.count()).where(Reservation.status.in_(ResStatus.OPEN))
                           .group_by(Reservation.pickup_slot_id)).all())
    return [{**openday_slot_out(s), "booked": used.get(s.id, 0), "ended": timeslots.slot_ended(s)} for s in slots]


@router.get("/openday/slots")
def openday_slots(db: Session = Depends(get_db)):
    return _slots_with_usage(db)


@router.get("/openday")
def openday_event(db: Session = Depends(get_db)):
    """Open Day 活動頁（不需登入）：日期與時段由 Admin 設定，數量為即時統計。"""
    s = all_settings(db)
    slots = _slots_with_usage(db)
    rows = db.execute(select(Item.listing_type, Item.status, func.count())
                      .where(Item.status.in_(list(S.RESERVABLE | {S.RESERVED})))
                      .group_by(Item.listing_type, Item.status)).all()

    def c(lt=None, st=None):
        return sum(n for l, t, n in rows if (lt is None or l == lt) and (st is None or t == st))

    upcoming = [x for x in slots if not x["ended"]]
    return {
        "name": s["open_day_name"], "location": s["open_day_location"], "intro": s.get("open_day_intro") or "",
        "semester_start_date": s["semester_start_date"], "no_show_rule": s["no_show_rule"],
        "reservation_limit": s["reservation_limit"],
        "dates": sorted({x["date"] for x in slots}),
        "slots": slots,
        "capacity": {"total": sum(x["capacity"] for x in upcoming), "booked": sum(x["booked"] for x in upcoming)},
        "stock": {"available": sum(c(st=x) for x in S.RESERVABLE), "reserved": c(st=S.RESERVED),
                  "in_warehouse": _in_stock_count(db), "on_site_now": c(st=S.AVAILABLE),
                  "donation_available": sum(c("donate", x) for x in S.RESERVABLE)},
    }


@router.get("/me/transactions")
def my_transactions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """交易紀錄：我買的（含捐贈領取）與我賣的。金額皆為模擬交易，沒有實際付款或撥款。"""
    bought = db.scalars(select(Reservation).where(Reservation.buyer_id == user.id).order_by(Reservation.id.desc())).all()
    sold = db.scalars(select(Reservation).join(Item).where(Item.seller_id == user.id).order_by(Reservation.id.desc())).all()

    def row(r: Reservation, side: str) -> dict:
        d = reservation_out(db, r, user)
        if side == "sale":
            d["buyer"] = {"name": r.buyer.name}  # 賣家只看到買家名稱
            pay = d["payment"]
            d["payout_label"] = ("免費捐贈，無款項" if not pay["required"] else
                                 "模擬交易：平台未實際收款，也不會撥款" if pay["state"] == "paid" else pay["label"])
        return d

    purchases = [row(r, "buy") for r in bought]
    paid = sum(p["payment"]["payment"]["amount"] for p in purchases if p["payment"]["state"] == "paid")
    return {"is_mock": True, "note": "所有金額皆為模擬交易紀錄，尚未串接真實金流，沒有實際付款、收款或撥款。",
            "purchases": purchases, "sales": [row(r, "sale") for r in sold], "mock_paid_total": paid}
