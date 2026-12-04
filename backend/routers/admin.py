from datetime import date as date_cls, datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..auth import ROLES, is_allowed_email, normalize_email, require_role, user_out
from ..config import TAIPEI
from ..database import get_db
from ..models import (AuditLog, Category, DropoffAppointment, DropoffSlot, Inspection, Item, ItemStatus as S,
                      MockPayment, Notification, OpenDaySlot, Reservation, ResStatus, StorageSlot, User, ReminderLog)
from ..serializers import (dropoff_slot_out, dt, inspection_out, item_out, openday_slot_out, reservation_out, slot_out)
from ..services import ai_status, dropoffs as dropoff_svc, payments as pay_svc, reservations as res_svc
from ..services.reminders import run_reminders
from ..settings_store import SETTING_SPECS, all_settings, set_setting

router = APIRouter(prefix="/api/admin", tags=["admin"])
admin_only = require_role("admin")


# ---------- 系統設定（日期、預訂上限…） ----------
@router.get("/settings")
def get_settings(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"values": all_settings(db), "specs": {k: {"type": t, "label": l} for k, (t, l) in SETTING_SPECS.items()}}


@router.put("/settings")
def put_settings(body: dict, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    for k, v in body.items():
        if k not in SETTING_SPECS:
            raise HTTPException(400, f"未知設定：{k}")
        kind = SETTING_SPECS[k][0]
        if kind == "datetime" and v:
            try:
                datetime.fromisoformat(v)
            except ValueError:
                raise HTTPException(400, f"{SETTING_SPECS[k][1]} 日期格式錯誤")
        if k == "reservation_limit" and not (1 <= int(v) <= 20):
            raise HTTPException(400, "預訂上限需介於 1–20")
        if k == "reminder_days_before" and not (1 <= int(v) <= 60):
            raise HTTPException(400, "提醒天數需介於 1–60")
    merged = {**all_settings(db), **body}
    deadline, move_out, move_in = (merged.get(k) for k in ("listing_deadline", "move_out_date", "semester_start_date"))
    def when(v):  # 沒有時區的值視為台灣時間，避免比較時出錯
        d = datetime.fromisoformat(v)
        return d if d.tzinfo else d.replace(tzinfo=TAIPEI)
    if deadline and move_out and when(deadline) > when(move_out):
        raise HTTPException(400, "上架截止時間不能晚於退宿日期")
    if move_out and move_in and when(move_out) >= when(move_in):
        raise HTTPException(400, "開學入宿日期必須晚於退宿日期")
    for k, v in body.items():
        set_setting(db, k, v)
    sm.log(db, user, "settings_update", detail=", ".join(body.keys()))
    db.commit()
    return all_settings(db)


@router.get("/stats")
def stats(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    items = dict(db.execute(select(Item.status, func.count()).group_by(Item.status)).all())
    res = dict(db.execute(select(Reservation.status, func.count()).group_by(Reservation.status)).all())
    users = db.scalar(select(func.count()).select_from(User))
    mock_total = db.scalar(select(func.coalesce(func.sum(MockPayment.amount), 0))
                           .where(MockPayment.status.in_(["mock_paid", "mock_recorded"])))
    return {"items": items, "reservations": res, "users": users, "mock_payment_total": mock_total,
            "status_labels": sm.STATUS_LABELS}


# ---------- 類別 ----------
class CategoryBody(BaseModel):
    name: str = Field(min_length=1, max_length=30)
    slug: str = Field(min_length=1, max_length=30, pattern=r"^[a-z0-9_]+$")
    is_electric: bool = False
    section: str = Field(default="daily", pattern=r"^(appliance|daily)$")
    reference_price: Optional[int] = Field(default=None, ge=0)
    sort: int = 0
    active: bool = True


@router.get("/categories")
def list_categories(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return [{"id": c.id, "name": c.name, "slug": c.slug, "is_electric": c.is_electric, "section": c.section,
             "reference_price": c.reference_price, "sort": c.sort, "active": c.active} for c in db.scalars(select(Category).order_by(Category.sort))]


@router.post("/categories")
def create_category(body: CategoryBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    if db.scalar(select(Category).where(Category.slug == body.slug)):
        raise HTTPException(409, "代碼重複")
    c = Category(**body.model_dump())
    db.add(c)
    db.commit()
    return {"id": c.id}


@router.put("/categories/{cid}")
def update_category(cid: int, body: CategoryBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    c = db.get(Category, cid)
    if not c:
        raise HTTPException(404, "類別不存在")
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    db.commit()
    return {"ok": True}


# ---------- 使用者與權限 ----------
class UserCreate(BaseModel):
    email: str
    name: str = ""
    roles: list[str]


class UserPatch(BaseModel):
    roles: Optional[list[str]] = None
    is_active: Optional[bool] = None
    name: Optional[str] = None


def _roles(roles: list[str]) -> str:
    bad = set(roles) - ROLES
    if bad or not roles:
        raise HTTPException(400, "角色只能是 buyer / seller / staff / admin")
    return ",".join(sorted(set(roles)))


@router.get("/users")
def users(q: Optional[str] = None, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    stmt = select(User).order_by(User.id)
    if q:
        stmt = stmt.where(User.email.like(f"%{q}%"))
    return [user_out(u) for u in db.scalars(stmt.limit(300))]


@router.post("/users")
def create_user(body: UserCreate, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    email = normalize_email(body.email)
    if not is_allowed_email(email):
        raise HTTPException(400, "請使用政大信箱")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "此信箱已存在，請直接修改權限")
    u = User(email=email, name=body.name or email.split("@")[0], roles=_roles(body.roles))
    db.add(u)
    sm.log(db, user, "user_create", detail=f"{email} roles={u.roles}")
    db.commit()
    return user_out(u)


@router.patch("/users/{uid}")
def patch_user(uid: int, body: UserPatch, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "使用者不存在")
    if u.id == user.id and ((body.roles is not None and "admin" not in body.roles) or body.is_active is False):
        raise HTTPException(400, "不能移除自己的管理員權限或停用自己")
    if body.roles is not None:
        u.roles = _roles(body.roles)
    if body.is_active is not None:
        u.is_active = body.is_active
    if body.name is not None:
        u.name = body.name
    sm.log(db, user, "user_update", detail=f"{u.email} roles={u.roles} active={u.is_active}")
    db.commit()
    return user_out(u)


# ---------- 地下室儲位 ----------
class SlotBulk(BaseModel):
    zone: Literal["山上", "山下"]
    prefix: str = Field(pattern=r"^[A-Z0-9-]{1,10}$")
    area: str
    count: int = Field(ge=1, le=200)
    start: int = Field(default=1, ge=1)


@router.get("/storage-slots")
def list_slots(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    occ = dict(db.execute(select(Item.storage_slot_id, Item.id).where(Item.storage_slot_id.is_not(None),
                                                                      Item.status.in_(list(S.IN_WAREHOUSE)))).all())
    return [{**slot_out(s), "active": s.active, "item_id": occ.get(s.id)} for s in db.scalars(select(StorageSlot).order_by(StorageSlot.code))]


@router.post("/storage-slots")
def create_slots(body: SlotBulk, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    created = 0
    for n in range(body.start, body.start + body.count):
        code = f"{body.prefix}-{n:02d}"
        if not db.scalar(select(StorageSlot).where(StorageSlot.code == code)):
            db.add(StorageSlot(code=code, zone=body.zone, area=body.area))
            created += 1
    db.commit()
    return {"created": created}


@router.patch("/storage-slots/{sid}")
def toggle_slot(sid: int, active: bool, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = db.get(StorageSlot, sid)
    if not s:
        raise HTTPException(404, "儲位不存在")
    if not active and db.scalar(select(Item.id).where(Item.storage_slot_id == s.id, Item.status.in_(list(S.IN_WAREHOUSE)))):
        raise HTTPException(409, "儲位仍有商品，無法停用")
    s.active = active
    db.commit()
    return {"ok": True}


# ---------- 入庫時段（退宿週 週一至週五 12:00–13:00） ----------
class DropoffWeek(BaseModel):
    week_start: date_cls
    dorm_areas: list[Literal["山上", "山下"]] = ["山上", "山下"]
    start_time: str = "12:00"
    end_time: str = "13:00"
    capacity: int = Field(default=30, ge=1, le=500)
    locations: dict[str, str] = {}


@router.get("/dropoff-slots")
def list_dropoff(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    used = dict(db.execute(select(DropoffAppointment.slot_id, func.count())
                           .where(DropoffAppointment.status.in_(["booked", "checked_in"])).group_by(DropoffAppointment.slot_id)).all())
    return [{**dropoff_slot_out(s), "booked": used.get(s.id, 0)}
            for s in db.scalars(select(DropoffSlot).order_by(DropoffSlot.date, DropoffSlot.dorm_area))]


@router.post("/dropoff-slots/week")
def gen_week(body: DropoffWeek, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    if body.week_start.weekday() != 0:
        raise HTTPException(400, "請選擇退宿週的星期一")
    created = 0
    for i in range(5):  # 週一至週五
        d = body.week_start + timedelta(days=i)
        for area in body.dorm_areas:
            if db.scalar(select(DropoffSlot).where(DropoffSlot.date == d, DropoffSlot.dorm_area == area,
                                                   DropoffSlot.start_time == body.start_time)):
                continue
            db.add(DropoffSlot(dorm_area=area, date=d, start_time=body.start_time, end_time=body.end_time,
                               capacity=body.capacity, location=body.locations.get(area, f"{area}宿舍地下室")))
            created += 1
    db.commit()
    return {"created": created}


class DropoffSlotBody(BaseModel):
    dorm_area: Literal["山上", "山下"]
    date: date_cls
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    capacity: int = Field(default=30, ge=1, le=500)
    location: str = Field(default="", max_length=100)


class SlotPatch(BaseModel):
    date: Optional[date_cls] = None
    start_time: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    capacity: Optional[int] = Field(default=None, ge=1, le=1000)
    location: Optional[str] = Field(default=None, max_length=100)


def _apply_slot_patch(s, body: SlotPatch, booked: int) -> None:
    """修改時段：名額不能低於已預約人數，結束時間必須晚於開始時間。"""
    if body.capacity is not None and body.capacity < booked:
        raise HTTPException(409, f"此時段已有 {booked} 人預約，名額不能少於 {booked}")
    start = body.start_time or s.start_time
    end = body.end_time or s.end_time
    if end <= start:
        raise HTTPException(400, "結束時間需晚於開始時間")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(s, k, v)


@router.post("/dropoff-slots")
def add_dropoff(body: DropoffSlotBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    if body.end_time <= body.start_time:
        raise HTTPException(400, "結束時間需晚於開始時間")
    s = DropoffSlot(dorm_area=body.dorm_area, date=body.date, start_time=body.start_time, end_time=body.end_time,
                    capacity=body.capacity, location=body.location or f"{body.dorm_area}宿舍地下室")
    db.add(s)
    sm.log(db, user, "dropoff_slot_create", detail=f"{body.date} {body.start_time} {body.dorm_area}")
    db.commit()
    return {**dropoff_slot_out(s), "booked": 0}


@router.patch("/dropoff-slots/{sid}")
def edit_dropoff(sid: int, body: SlotPatch, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = db.scalar(select(DropoffSlot).where(DropoffSlot.id == sid).with_for_update())
    if not s:
        raise HTTPException(404, "時段不存在")
    booked = db.scalar(select(func.count()).select_from(DropoffAppointment).where(
        DropoffAppointment.slot_id == sid, DropoffAppointment.status.in_(["booked", "checked_in"]))) or 0
    before = (s.date, s.start_time, s.end_time, s.location)
    _apply_slot_patch(s, body, booked)
    sm.log(db, user, "dropoff_slot_update", detail=f"slot {sid}: {body.model_dump(exclude_none=True)}")
    if (s.date, s.start_time, s.end_time, s.location) != before:  # 通知已預約此時段的賣家
        for a in db.scalars(select(DropoffAppointment).where(DropoffAppointment.slot_id == sid,
                                                              DropoffAppointment.status == "booked")):
            db.add(Notification(user_id=a.seller_id, title="入庫時段已變更",
                                body=f"「{a.item.title}」的入庫時段改為 {s.date:%m/%d} {s.start_time}–{s.end_time}。"))
    db.commit()
    return {**dropoff_slot_out(s), "booked": booked}


@router.delete("/dropoff-slots/{sid}")
def del_dropoff(sid: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = db.get(DropoffSlot, sid)
    if not s:
        raise HTTPException(404, "時段不存在")
    if db.scalar(select(DropoffAppointment.id).where(DropoffAppointment.slot_id == sid, DropoffAppointment.status != "cancelled")):
        raise HTTPException(409, "已有預約，無法刪除")
    db.delete(s)
    db.commit()
    return {"ok": True}


@router.get("/dropoff-appointments")
def list_appointments(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(DropoffAppointment).order_by(DropoffAppointment.id.desc()).limit(300)).all()
    return [{"id": a.id, "status": a.status, "slot": dropoff_slot_out(a.slot), "item_id": a.item_id,
             "item_title": a.item.title, "seller": a.item.seller.email, "checked_in_at": dt(a.checked_in_at)} for a in rows]


# ---------- Open Day 時段 ----------
class OpenDayBody(BaseModel):
    date: date_cls
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    capacity: int = Field(default=40, ge=1, le=1000)
    location: str = ""


@router.get("/openday-slots")
def list_openday(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    used = dict(db.execute(select(Reservation.pickup_slot_id, func.count()).where(Reservation.status.in_(ResStatus.OPEN))
                           .group_by(Reservation.pickup_slot_id)).all())
    return [{**openday_slot_out(s), "booked": used.get(s.id, 0)}
            for s in db.scalars(select(OpenDaySlot).order_by(OpenDaySlot.date, OpenDaySlot.start_time))]


@router.post("/openday-slots")
def add_openday(body: OpenDayBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    if body.end_time <= body.start_time:
        raise HTTPException(400, "結束時間需晚於開始時間")
    s = OpenDaySlot(date=body.date, start_time=body.start_time, end_time=body.end_time, capacity=body.capacity,
                    location=body.location)
    db.add(s)
    db.commit()
    return openday_slot_out(s)


@router.patch("/openday-slots/{sid}")
def edit_openday(sid: int, body: SlotPatch, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = db.scalar(select(OpenDaySlot).where(OpenDaySlot.id == sid).with_for_update())
    if not s:
        raise HTTPException(404, "時段不存在")
    booked = db.scalar(select(func.count()).select_from(Reservation).where(
        Reservation.pickup_slot_id == sid, Reservation.status.in_(ResStatus.OPEN))) or 0
    before = (s.date, s.start_time, s.end_time, s.location)
    _apply_slot_patch(s, body, booked)
    sm.log(db, user, "openday_slot_update", detail=f"slot {sid}: {body.model_dump(exclude_none=True)}")
    if (s.date, s.start_time, s.end_time, s.location) != before:  # 日期、時間或地點改了：通知已選此時段的買家
        for r in db.scalars(select(Reservation).where(Reservation.pickup_slot_id == sid, Reservation.status.in_(ResStatus.OPEN))):
            db.add(Notification(user_id=r.buyer_id, title="Open Day 取貨時段已變更",
                                body=f"「{r.item.title}」的取貨時段改為 {s.date:%m/%d} {s.start_time}–{s.end_time}"
                                     f"{'，地點：' + s.location if s.location else ''}。如無法配合，請到「我的預訂」改選其他時段。"))
    db.commit()
    return {**openday_slot_out(s), "booked": booked}


@router.delete("/openday-slots/{sid}")
def del_openday(sid: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    s = db.get(OpenDaySlot, sid)
    if not s:
        raise HTTPException(404, "時段不存在")
    if db.scalar(select(Reservation.id).where(Reservation.pickup_slot_id == sid, Reservation.status.in_(ResStatus.OPEN))):
        raise HTTPException(409, "已有買家選擇此時段，無法刪除")
    db.delete(s)
    db.commit()
    return {"ok": True}


# ---------- 商品 ----------
@router.get("/items")
def all_items(status: Optional[str] = None, q: Optional[str] = None, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    stmt = select(Item).order_by(Item.id.desc())
    if status:
        stmt = stmt.where(Item.status.in_(status.split(",")))
    if q:
        stmt = stmt.where(Item.title.like(f"%{q}%"))
    out = []
    for i in db.scalars(stmt.limit(300)):
        d = item_out(db, i, user)
        d["seller_email"] = i.seller.email
        d["admin_targets"] = sm.allowed_targets(i, "admin")
        out.append(d)
    return out


class StatusBody(BaseModel):
    to: str
    reason: str = ""


@router.post("/items/{item_id}/status")
def set_status(item_id: int, body: StatusBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    # 鎖定商品列並讀取最新狀態：避免與同時進行的預訂互相覆蓋（例如把剛被預訂的商品改回已入庫）
    item = sm.lock_item(db, item_id)
    if not item:
        raise HTTPException(404, "找不到商品")
    if item.status == S.RESERVED:
        raise HTTPException(409, "已預訂商品請從訂單管理取消或標記未取貨")
    sm.transition(db, item, body.to, user, "admin", body.reason or "admin action")
    if body.to == S.CANCELLED:
        # 同步作廢尚未報到的入庫預約與 QR Code，釋放時段名額與儲位
        dropoff_svc.cancel_open_appointment(db, item)
        item.storage_slot_id = None
        db.add(Notification(user_id=item.seller_id, title="商品已由管理員取消",
                            body=f"「{item.title}」已取消。{body.reason}".strip()))
    db.commit()
    return item_out(db, item, user)


# ---------- 訂單 ----------
@router.get("/reservations")
def all_reservations(status: Optional[str] = None, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    stmt = select(Reservation).order_by(Reservation.id.desc())
    if status:
        stmt = stmt.where(Reservation.status.in_(status.split(",")))
    return [reservation_out(db, r, user) for r in db.scalars(stmt.limit(300))]


class ReasonBody(BaseModel):
    reason: str = ""


@router.post("/reservations/{rid}/cancel")
def admin_cancel(rid: int, body: ReasonBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    r = res_svc.lock(db, rid)
    if not r:
        raise HTTPException(404, "找不到訂單")
    res_svc.cancel(db, r, user, "admin", body.reason or "管理員取消")
    return reservation_out(db, r, user)


@router.post("/reservations/{rid}/no-show")
def no_show(rid: int, body: ReasonBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    r = res_svc.lock(db, rid)
    if not r:
        raise HTTPException(404, "找不到訂單")
    res_svc.cancel(db, r, user, "admin", body.reason or "未於 Open Day 取貨", status=ResStatus.NO_SHOW)
    return reservation_out(db, r, user)


# ---------- 品管紀錄、通知、金流紀錄、稽核 ----------
@router.get("/inspections")
def inspections(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(Inspection).order_by(Inspection.id.desc()).limit(300)).all()
    return [{**inspection_out(i), "item_id": i.item_id, "item_title": db.get(Item, i.item_id).title} for i in rows]


class NotifyBody(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    body: str = ""
    user_email: Optional[str] = None


@router.get("/notifications")
def list_notifications(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).where(Notification.user_id.is_(None)).order_by(Notification.id.desc()).limit(100))
    return [{"id": n.id, "title": n.title, "body": n.body, "created_at": dt(n.created_at)} for n in rows]


@router.post("/notifications")
def notify(body: NotifyBody, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    target = None
    if body.user_email:
        target = db.scalar(select(User).where(User.email == normalize_email(body.user_email)))
        if not target:
            raise HTTPException(404, "找不到使用者")
    db.add(Notification(user_id=target.id if target else None, title=body.title, body=body.body))
    db.commit()
    return {"ok": True}


@router.get("/ai/status")
def get_ai_status(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return ai_status.status(db)


@router.post("/ai/verify")
def verify_ai(user: User = Depends(admin_only)):
    return ai_status.verify()


@router.get("/reminders")
def reminder_log(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(ReminderLog).order_by(ReminderLog.id.desc()).limit(200)).all()
    return [{"id": r.id, "kind": r.kind, "ref_key": r.ref_key, "user_id": r.user_id, "created_at": dt(r.created_at)} for r in rows]


@router.post("/reminders/run")
def reminders_run(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """立即檢查並發送提醒（平常由背景排程自動執行；已發過的不會重複發送）。"""
    sent = run_reminders(db)
    sm.log(db, user, "reminders_run", detail=str(sent))
    db.commit()
    return sent


@router.get("/payments")
def payments(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """模擬交易紀錄：皆為模擬，沒有實際收款或撥款。"""
    rows = []
    paid = refunded = 0
    for p in db.scalars(select(MockPayment).order_by(MockPayment.id.desc())):
        r = p.reservation
        if p.status == "mock_refunded":
            refunded += p.amount
        else:
            paid += p.amount
        rows.append({**pay_svc.payment_out(p), "reservation_id": p.reservation_id,
                     "reservation_status": r.status, "item_id": r.item_id, "item_title": r.item.title,
                     "buyer_email": r.buyer.email, "seller_email": r.item.seller.email})
    return {"is_mock": True, "paid_total": paid, "refunded_total": refunded, "rows": rows}


@router.get("/audit")
def audit(item_id: Optional[int] = None, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(300)
    if item_id:
        stmt = stmt.where(AuditLog.item_id == item_id)
    return [{"id": a.id, "actor_id": a.actor_id, "action": a.action, "item_id": a.item_id, "from": a.from_status,
             "to": a.to_status, "detail": a.detail, "created_at": dt(a.created_at)} for a in db.scalars(stmt)]
