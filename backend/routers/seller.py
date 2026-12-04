import json
import logging
import uuid
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..auth import require_role
from ..config import IMAGE_TYPES, MAX_IMAGE_BYTES, MAX_VIDEO_BYTES, TAIPEI, UPLOAD_DIR, VIDEO_TYPES
from ..database import get_db
from ..models import (AIAnalysis, Category, DropoffAppointment, DropoffSlot, Inspection, Item, ItemPhoto,
                      ItemStatus as S, Notification, StorageSlot, User, utcnow)
from ..serializers import appointment_out, dropoff_slot_out, inspection_out, item_out
from ..services import dropoffs as dropoff_svc, qr
from ..services.ai_copywriter import get_copywriter
from ..services import pricing
from ..services.ai_vision import get_vision_provider
from ..settings_store import get_setting

log = logging.getLogger("dorm_exchange.seller")
router = APIRouter(prefix="/api/seller", tags=["seller"])
seller_only = require_role("seller")


def own_item(db: Session, item_id: int, user: User) -> Item:
    item = sm.lock_item(db, item_id)  # 鎖定後再檢查狀態，避免與工作人員報到、品管同時進行
    if not item or item.seller_id != user.id:
        raise HTTPException(404, "找不到商品")
    return item


def require_draft(item: Item):
    if item.status != S.DRAFT:
        raise HTTPException(409, "只有草稿狀態可以編輯，請先撤回")


class ItemCreate(BaseModel):
    listing_type: Literal["sell", "donate"] = "sell"


class ItemUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=60)
    brand: Optional[str] = Field(default=None, max_length=60)
    model_number: Optional[str] = Field(default=None, max_length=60)
    category_id: Optional[int] = None
    listing_type: Optional[Literal["sell", "donate"]] = None
    price: Optional[int] = Field(default=None, ge=0, le=100000)
    length_cm: Optional[float] = Field(default=None, gt=0, le=500)
    width_cm: Optional[float] = Field(default=None, gt=0, le=500)
    height_cm: Optional[float] = Field(default=None, gt=0, le=500)
    dims_source: Optional[Literal["ar", "ar_edited", "manual"]] = None
    seller_condition: Optional[int] = Field(default=None, ge=1, le=5)
    usage_period: Optional[Literal["lt1", "1to2", "gt2"]] = None
    has_manual: Optional[bool] = None
    accessories: Optional[Literal["full", "partial", "none"]] = None
    function_status: Optional[Literal["normal", "partial", "not_tested"]] = None
    defects_note: Optional[str] = Field(default=None, max_length=300)
    description: Optional[str] = Field(default=None, max_length=1000)
    description_confirmed: Optional[bool] = None


def deadline_passed(db: Session) -> bool:
    dl = get_setting(db, "listing_deadline")
    if not dl:
        return False
    try:
        d = datetime.fromisoformat(dl)
    except ValueError:
        return False
    if d.tzinfo is None:
        d = d.replace(tzinfo=TAIPEI)
    return datetime.now(TAIPEI) > d


@router.post("/items")
def create_item(body: ItemCreate, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    if deadline_passed(db):
        raise HTTPException(400, "本學期上架已截止")
    item = Item(seller_id=user.id, listing_type=body.listing_type, price=0)
    db.add(item)
    db.flush()
    sm.log(db, user, "create", item.id, None, S.DRAFT)
    db.commit()
    return item_out(db, item, user, detail=True)


@router.patch("/items/{item_id}")
def update_item(item_id: int, body: ItemUpdate, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    data = body.model_dump(exclude_unset=True)
    if "category_id" in data and data["category_id"] is not None and not db.get(Category, data["category_id"]):
        raise HTTPException(400, "類別不存在")
    content_fields = set(data) - {"description", "description_confirmed"}
    old_description = item.description
    for k, v in data.items():
        setattr(item, k, v.strip() if isinstance(v, str) else v)
    if item.listing_type == "donate":
        item.price = 0
    if "description" in data and (item.description != old_description or not item.description_source):
        item.description_source = "manual"  # 賣家改寫過生成的草稿，就不再標示為 AI／範本產生
    # 商品資料改了，描述需要重新確認
    if content_fields and "description_confirmed" not in data:
        item.description_confirmed = False
    if any(k in data for k in ("length_cm", "width_cm", "height_cm")) and "dims_source" not in data:
        item.dims_source = "manual"
    db.commit()
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/photos")
async def upload_photo(item_id: int, file: UploadFile = File(...), kind: str = Form("photo"),
                       user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    types = IMAGE_TYPES if kind == "photo" else VIDEO_TYPES if kind == "video" else None
    if types is None or file.content_type not in types:
        raise HTTPException(400, "檔案格式不支援（照片：JPG/PNG/WebP；影片：MP4/WebM/MOV）")
    limit = MAX_IMAGE_BYTES if kind == "photo" else MAX_VIDEO_BYTES
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(400, f"檔案太大（上限 {limit // 1024 // 1024} MB）")
    count = sum(1 for p in item.photos if p.kind == kind)
    if count >= (8 if kind == "photo" else 2):
        raise HTTPException(400, "已達上傳數量上限")
    name = f"{uuid.uuid4().hex}{types[file.content_type]}"
    (UPLOAD_DIR / name).write_bytes(data)
    if kind == "photo":
        try:
            from PIL import Image
            with Image.open(UPLOAD_DIR / name) as im:
                im.verify()
        except Exception:
            (UPLOAD_DIR / name).unlink(missing_ok=True)
            raise HTTPException(400, "無法讀取此圖片")
    db.add(ItemPhoto(item_id=item.id, path=name, kind=kind))
    item.description_confirmed = False
    db.commit()
    db.refresh(item)
    return item_out(db, item, user, detail=True)


@router.delete("/items/{item_id}/photos/{photo_id}")
def delete_photo(item_id: int, photo_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    p = db.get(ItemPhoto, photo_id)
    if not p or p.item_id != item.id:
        raise HTTPException(404, "找不到照片")
    (UPLOAD_DIR / p.path).unlink(missing_ok=True)
    db.delete(p)
    db.commit()
    db.refresh(item)
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/ai/analyze")
def ai_analyze(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    images = [UPLOAD_DIR / p.path for p in item.photos if p.kind == "photo"]
    if not images:
        raise HTTPException(400, "請先上傳至少一張商品照片")
    provider = get_vision_provider()
    try:
        result = provider.analyze(images, {"title": item.title})
    except Exception as e:  # AI 服務失敗不影響上架，改為手動填寫
        log.exception("vision provider failed")
        raise HTTPException(502, f"AI 分析暫時無法使用，請手動填寫外觀狀況（{type(e).__name__}）")
    db.add(AIAnalysis(item_id=item.id, kind="vision", provider=result.provider, is_demo=result.is_demo,
                      result_json=result.model_dump_json()))
    db.commit()
    out = result.model_dump()
    if result.category_guess:
        cat = db.scalar(select(Category).where(Category.slug == result.category_guess))
        out["category_id"] = cat.id if cat else None
    return out


@router.post("/items/{item_id}/ai/describe")
def ai_describe(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    facts = {"title": item.title, "category": item.category.name if item.category else None,
             "brand": item.brand, "model_number": item.model_number,
             "usage_period": item.usage_period, "seller_condition": item.seller_condition,
             "defects_note": item.defects_note, "has_manual": item.has_manual, "accessories": item.accessories,
             "function_status": item.function_status, "is_electric": item.is_electric,
             "length_cm": item.length_cm, "width_cm": item.width_cm, "height_cm": item.height_cm,
             "listing_type": item.listing_type}
    writer = get_copywriter()
    try:
        res = writer.write(facts)
    except Exception as e:
        log.exception("copywriter failed")
        raise HTTPException(502, f"文案生成暫時無法使用，請手動輸入描述（{type(e).__name__}）")
    db.add(AIAnalysis(item_id=item.id, kind="copy", provider=res.provider, is_demo=res.is_demo,
                      result_json=res.model_dump_json()))
    item.description = res.text
    item.description_source = res.provider
    item.description_confirmed = False
    db.commit()
    return {**res.model_dump(), "item": item_out(db, item, user, detail=True)}


@router.get("/price-suggestion")
def price_suggestion(category_id: Optional[int] = None, item_id: Optional[int] = None,
                     user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """建議售價（規則估算，非 AI）。帶 item_id 時依該商品的外觀自評與使用時間調整。"""
    item = own_item(db, item_id, user) if item_id else None
    cid = category_id or (item.category_id if item else None)
    cat = db.get(Category, cid) if cid else None
    if not cat:
        raise HTTPException(404, "類別不存在")
    return pricing.suggest(db, cat, item.seller_condition if item else None, item.usage_period if item else None,
                           exclude_item_id=item.id if item else None)


class ARMeasurement(BaseModel):
    length_cm: float = Field(gt=0, le=500)
    width_cm: float = Field(gt=0, le=500)
    height_cm: float = Field(gt=0, le=500)
    device: str = Field(default="", max_length=200)


@router.post("/items/{item_id}/ar-measurement")
def save_ar_measurement(item_id: int, body: ARMeasurement, user: User = Depends(seller_only),
                        db: Session = Depends(get_db)):
    """記錄裝置實際量到的 AR 數值（原始值留存供工作人員比對），並設為商品尺寸。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    dims = [round(body.length_cm, 1), round(body.width_cm, 1), round(body.height_cm, 1)]
    db.add(AIAnalysis(item_id=item.id, kind="ar", provider="webxr-hit-test", is_demo=False,
                      result_json=json.dumps({"length_cm": dims[0], "width_cm": dims[1], "height_cm": dims[2],
                                              "device": body.device}, ensure_ascii=False)))
    item.length_cm, item.width_cm, item.height_cm = dims
    item.dims_source = "ar"
    item.description_confirmed = False
    db.commit()
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/submit")
def submit(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    sm.transition(db, item, S.PENDING, user, "owner", "seller submitted listing")
    db.add(Notification(user_id=user.id, title="刊登已送出", body=f"「{item.title}」請預約地下室入庫時段。"))
    db.commit()
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/withdraw")
def withdraw(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    sm.transition(db, item, S.DRAFT, user, "owner", "seller withdrew to edit")
    dropoff_svc.cancel_open_appointment(db, item)
    db.commit()
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/cancel")
def cancel_item(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    if item.status == S.PENDING:
        sm._check_conditions(db, item, S.DRAFT)  # 已入庫報到者不可自行取消
    sm.transition(db, item, S.CANCELLED, user, "owner", "seller cancelled")
    dropoff_svc.cancel_open_appointment(db, item)
    db.commit()
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/donate")
def accept_donation(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    sm.transition(db, item, S.DONATION, user, "owner", "seller agreed to donate/recycle")
    db.commit()
    return item_out(db, item, user, detail=True)


@router.get("/items")
def my_items(user: User = Depends(seller_only), db: Session = Depends(get_db)):
    items = db.scalars(select(Item).where(Item.seller_id == user.id).order_by(Item.id.desc())).all()
    out = []
    for it in items:
        d = item_out(db, it, user, detail=True)
        a = db.scalar(select(DropoffAppointment).where(DropoffAppointment.item_id == it.id)
                      .order_by(DropoffAppointment.id.desc()))
        d["appointment"] = appointment_out(db, a, with_qr=bool(a and a.status == "booked")) if a and a.status != "cancelled" else None
        ins = db.scalar(select(Inspection).where(Inspection.item_id == it.id).order_by(Inspection.id.desc()))
        d["inspection"] = inspection_out(ins) if ins else None
        out.append(d)
    return out


# ---------- 地下室入庫預約 ----------

@router.get("/dropoff-slots")
def dropoff_slots(dorm_area: str, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    slots = db.scalars(select(DropoffSlot).where(DropoffSlot.dorm_area == dorm_area)
                       .order_by(DropoffSlot.date, DropoffSlot.start_time)).all()
    used = dict(db.execute(select(DropoffAppointment.slot_id, func.count())
                           .where(DropoffAppointment.status.in_(["booked", "checked_in"]))
                           .group_by(DropoffAppointment.slot_id)).all())
    return [{**dropoff_slot_out(s), "booked": used.get(s.id, 0), "past": dropoff_svc.slot_ended(s)} for s in slots]


class AppointmentCreate(BaseModel):
    item_id: int
    slot_id: int


@router.post("/appointments")
def book_dropoff(body: AppointmentCreate, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, body.item_id, user)
    if item.status != S.PENDING:
        raise HTTPException(409, "請先完成刊登送出，再預約入庫")
    # 鎖定時段列（PostgreSQL：FOR UPDATE；SQLite 已由 BEGIN IMMEDIATE 序列化），避免超額預約
    slot = db.scalar(select(DropoffSlot).where(DropoffSlot.id == body.slot_id).with_for_update())
    if not slot:
        raise HTTPException(404, "時段不存在")
    if dropoff_svc.slot_ended(slot):
        raise HTTPException(400, "此時段已結束，請選擇其他時段")
    exists = db.scalar(select(DropoffAppointment).where(DropoffAppointment.item_id == item.id,
                                                        DropoffAppointment.status.in_(["booked", "checked_in"])))
    if exists:
        raise HTTPException(409, "此商品已有入庫預約")
    booked = db.scalar(select(func.count()).select_from(DropoffAppointment).where(
        DropoffAppointment.slot_id == slot.id, DropoffAppointment.status.in_(["booked", "checked_in"]))) or 0
    if booked >= slot.capacity:
        raise HTTPException(409, "此時段已額滿，請選擇其他時段")

    # 預計儲位：同區域中尚未被佔用或預定的第一個儲位（實際儲位由 Staff 入庫時確認）
    taken = set(db.scalars(select(Item.storage_slot_id).where(Item.storage_slot_id.is_not(None),
                                                              Item.status.in_(list(S.IN_WAREHOUSE))))) | \
        set(db.scalars(select(Item.planned_slot_id).where(Item.planned_slot_id.is_not(None), Item.status == S.PENDING)))
    planned = db.scalar(select(StorageSlot).where(StorageSlot.zone == slot.dorm_area, StorageSlot.active == True,  # noqa: E712
                                                  StorageSlot.id.not_in(taken or {0})).order_by(StorageSlot.code))
    item.planned_slot_id = planned.id if planned else None

    a = DropoffAppointment(item_id=item.id, seller_id=user.id, slot_id=slot.id)
    db.add(a)
    db.flush()
    qr.issue(db, "dropoff", a.id, user.id)
    if not user.dorm_area:
        user.dorm_area = slot.dorm_area
    sm.log(db, user, "dropoff_booked", item.id, detail=f"slot {slot.id}")
    db.add(Notification(user_id=user.id, title="入庫預約成功",
                        body=f"{slot.date.isoformat()} {slot.start_time}–{slot.end_time} 請攜帶「{item.title}」與 QR Code 至{slot.location or slot.dorm_area + '地下室'}。"))
    db.commit()
    return {"appointment": appointment_out(db, a), "item": item_out(db, item, user, detail=True)}


@router.delete("/appointments/{appt_id}")
def cancel_dropoff(appt_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    a = db.get(DropoffAppointment, appt_id)
    if not a or a.seller_id != user.id:
        raise HTTPException(404, "找不到預約")
    # 與工作人員報到相同的取鎖順序：先商品、再預約，並讀取最新狀態
    sm.lock_item(db, a.item_id)
    a = db.scalar(select(DropoffAppointment).where(DropoffAppointment.id == appt_id).with_for_update()
                  .execution_options(populate_existing=True))
    if a.status != "booked":
        raise HTTPException(409, "已報到的預約無法取消")
    a.status = "cancelled"
    qr.revoke_for(db, "dropoff", a.id)
    a.item.planned_slot_id = None
    db.commit()
    return {"ok": True}
