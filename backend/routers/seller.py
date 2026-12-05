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
from ..models import AIAnalysis, Category, Inspection, Item, ItemPhoto, ItemStatus as S, User, WarehouseInventory
from ..serializers import dt, inspection_out, item_out
from ..services import checkin
from ..services import review as review_svc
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
    """可以修改商品資料的狀態：草稿，或審核員要求補件（Revision Requested）。送審中與審核通過後都不能直接修改。"""
    if item.status not in S.EDITABLE:
        raise HTTPException(409, "只有草稿或「需要修改」的商品可以編輯")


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
    function_status: Optional[Literal["normal", "partial", "not_tested", "not_applicable"]] = None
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


class SubmitBody(BaseModel):
    note: str = Field(default="", max_length=500)  # 給審核員的補充說明


@router.post("/items/{item_id}/submit")
@router.post("/items/{item_id}/publish")  # 舊路徑：同樣只會送審，不會直接上架或產生 QR Code
def submit_for_review(item_id: int, body: Optional[SubmitBody] = None, user: User = Depends(seller_only),
                      db: Session = Depends(get_db)):
    """Submit for Review：檢查必填欄位 → 建立審核申請 → 狀態 Pending Review → 通知審核員。
    此時不產生入庫 QR Code、不出現在 Marketplace、買家不能預訂；要等 Reviewer 核准。"""
    item = own_item(db, item_id, user)
    if deadline_passed(db):
        raise HTTPException(400, "本學期上架已截止")
    rv = review_svc.submit(db, item, user, body.note if body else "")
    db.commit()
    return {"item": item_out(db, item, user, detail=True), "review": review_svc.review_out(rv), "qr": None}


@router.get("/items/{item_id}/checkin")
def checkin_info(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = db.get(Item, item_id)
    if not item or item.seller_id != user.id:
        raise HTTPException(404, "找不到商品")
    return {"item": item_out(db, item, user, detail=True), **_checkin_summary(db, item)}


def _checkin_summary(db: Session, item: Item) -> dict:
    tok = checkin.latest(db, item.id)
    inv = db.scalar(select(WarehouseInventory).where(WarehouseInventory.item_id == item.id)
                    .order_by(WarehouseInventory.id.desc()))
    show = tok and (tok.status == "used" or (tok.status == "active" and checkin.awaiting_checkin(db, item)))
    return {"qr": checkin.qr_out(tok) if show else None,
            "stock_state": sm.stock_state(db, item),
            "checkins": checkin.history(db, item.id),
            "inventory": {"status": inv.status, "stored_at": dt(inv.stored_at), "released_at": dt(inv.released_at),
                          "slot": inv.storage_slot.code} if inv else None}


@router.post("/items/{item_id}/withdraw")
def withdraw(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    sm.transition(db, item, S.DRAFT, user, "owner", "seller withdrew to edit")
    checkin.revoke(db, item.id)  # 撤回後舊的入庫 QR 作廢，重新上架時會產生新的
    db.commit()
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/cancel")
def cancel_item(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    if item.status == S.PENDING_REVIEW:
        review_svc.close_pending(db, item, "seller", user, "賣家取消刊登")
    sm.transition(db, item, S.CANCELLED, user, "owner", "seller cancelled")
    checkin.revoke(db, item.id)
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
        d.update(_checkin_summary(db, it))
        ins = db.scalar(select(Inspection).where(Inspection.item_id == it.id).order_by(Inspection.id.desc()))
        d["inspection"] = inspection_out(ins) if ins else None
        d["review"] = review_svc.review_out(review_svc.latest_review(db, it.id))
        d["unread_messages"] = review_svc.unread_count(db, "seller", item_id=it.id)
        out.append(d)
    return out


# ---------- My Review Status：審核結果與審核員私訊 ----------
def _own_item_readonly(db: Session, item_id: int, user: User) -> Item:
    item = db.get(Item, item_id)
    if not item or item.seller_id != user.id:  # 只能看自己的商品；別人的商品一律 404
        raise HTTPException(404, "找不到商品")
    return item


@router.get("/items/{item_id}/review")
def review_status(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """賣家查看審核狀態、拒絕原因、補件要求、審核歷史，以及與審核員的對話（讀取時把審核員訊息標記為已讀）。"""
    item = _own_item_readonly(db, item_id, user)
    review_svc.mark_read(db, item.id, "seller")
    db.commit()
    rows = db.scalars(select(review_svc.ProductReview).where(review_svc.ProductReview.item_id == item.id)
                      .order_by(review_svc.ProductReview.id.desc())).all()
    return {"item": item_out(db, item, user, detail=True), **_checkin_summary(db, item),
            "reviews": [review_svc.review_out(r) for r in rows],
            "history": review_svc.item_history(db, item.id),
            "messages": review_svc.messages(db, item.id),
            "can_message": review_svc.has_submission(db, item.id),
            "can_edit": item.status in S.EDITABLE,
            "can_resubmit": item.status == S.REVISION_REQUESTED}


class MessageBody(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


@router.post("/items/{item_id}/messages")
def send_message(item_id: int, body: MessageBody, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """賣家針對自己的刊登申請傳訊息給審核員。"""
    item = _own_item_readonly(db, item_id, user)
    msg = review_svc.send_message(db, item, body.body, seller=user)
    db.commit()
    return review_svc.message_out(msg)


@router.get("/review-inbox")
def review_inbox(user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """賣家所有商品的審核員未讀訊息數量（顯示在賣家中心）。"""
    return {"unread": review_svc.unread_count(db, "seller", seller_id=user.id)}
