import json
import logging
import re
import uuid
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..auth import get_current_user, has_role, require_role
from ..config import IMAGE_TYPES, MAX_IMAGE_BYTES, MAX_VIDEO_BYTES, TAIPEI, VIDEO_TYPES
from ..database import get_db
from ..models import AIAnalysis, Category, Inspection, Item, ItemPhoto, ItemStatus as S, User, WarehouseInventory, utcnow
from ..serializers import dt, inspection_out, item_out
from ..services import checkin
from ..services import review as review_svc
from ..services.ai_copywriter import get_copywriter, get_marketing_copywriter
from ..services import photo_measure, pricing
from ..services.ai_vision import NamedImage, get_vision_provider
from ..settings_store import get_setting
from ..storage import MEASURE, PHOTOS, StorageError, get_storage

log = logging.getLogger("dorm_exchange.seller")
router = APIRouter(prefix="/api/seller", tags=["seller"])
seller_only = require_role("seller")


def own_item(db: Session, item_id: int, user: User) -> Item:
    item = sm.lock_item(db, item_id)  # 鎖定後再檢查狀態，避免與工作人員報到、品管同時進行
    if not item or item.seller_id != user.id:
        raise HTTPException(404, "找不到商品")
    return item


def require_draft(item: Item):
    """可以修改商品資料的狀態：草稿、審核員要求補件（Revision Requested）、審核未通過（修正後可重新送審）。
    送審中與審核通過後都不能直接修改。"""
    if item.status not in S.EDITABLE:
        raise HTTPException(409, "只有草稿、「需要修改」或「審核未通過」的商品可以編輯")


class ItemCreate(BaseModel):
    listing_type: Literal["sell", "donate"] = "sell"


class ItemUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=60)
    brand: Optional[str] = Field(default=None, max_length=60)
    model_number: Optional[str] = Field(default=None, max_length=60)
    category_id: Optional[int] = None
    listing_type: Optional[Literal["sell", "donate"]] = None
    price: Optional[int] = Field(default=None, ge=0, le=100000)
    original_price: Optional[int] = Field(default=None, ge=1, le=1000000)  # 選填；送 null 代表清除
    length_cm: Optional[float] = Field(default=None, gt=0, le=500)
    width_cm: Optional[float] = Field(default=None, gt=0, le=500)
    height_cm: Optional[float] = Field(default=None, gt=0, le=500)
    # 舊版相容：PATCH 帶尺寸＝手動輸入（必須長寬高一起送）。手機 AR 的數值只能透過 /ar-measurement 寫入。
    dims_source: Optional[Literal["manual"]] = None
    seller_condition: Optional[int] = Field(default=None, ge=1, le=5)
    usage_period: Optional[Literal["lt1", "1to2", "gt2"]] = None
    has_manual: Optional[bool] = None
    accessories: Optional[Literal["full", "partial", "none"]] = None
    function_status: Optional[Literal["normal", "partial", "not_tested", "not_applicable"]] = None
    defects_note: Optional[str] = Field(default=None, max_length=300)
    description: Optional[str] = Field(default=None, max_length=1000)   # 舊版相容：等同 general_description
    general_description: Optional[str] = Field(default=None, max_length=1000)
    marketing_description: Optional[str] = Field(default=None, max_length=1000)
    description_type: Optional[Literal["general", "marketing"]] = None   # 賣家選擇公開哪一則
    description_confirmed: Optional[bool] = None


DESC_FIELDS = {"description", "general_description", "marketing_description", "description_type", "description_confirmed"}


def sync_public_description(item: Item) -> None:
    """正式公開的 description ＝ 賣家選擇的那一則（未選行銷描述時一律使用一般描述）。"""
    if item.description_type == "marketing" and item.marketing_description.strip():
        item.description = item.marketing_description
    else:
        item.description_type = "general"
        item.description = item.general_description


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
    data.pop("dims_source", None)
    dim_vals = {k: data.pop(k) for k in DIM_KEYS if k in data}
    if dim_vals:
        _set_manual_dims(item, dim_vals)
    if "category_id" in data and data["category_id"] is not None and not db.get(Category, data["category_id"]):
        raise HTTPException(400, "類別不存在")
    if "description" in data:  # 舊版欄位：寫入一般描述
        legacy = data.pop("description")
        data.setdefault("general_description", legacy)
    if data.get("description_type") == "marketing":
        m = data.get("marketing_description", item.marketing_description) or ""
        if not m.strip():
            raise HTTPException(400, "請先生成或輸入行銷描述，再選擇使用行銷描述")
    # 原價只用來算建議價，不會寫進商品描述，所以改原價不需要重新確認描述
    content_fields = set(data) - DESC_FIELDS - {"original_price"}
    old_general, old_marketing = item.general_description, item.marketing_description
    for k, v in data.items():
        setattr(item, k, v.strip() if isinstance(v, str) else v)
    if item.listing_type == "donate":
        item.price = 0
    if "general_description" in data and (item.general_description != old_general or not item.description_source):
        item.description_source = "manual"  # 賣家改寫過生成的草稿，就不再標示為 AI／範本產生
    if "marketing_description" in data and item.marketing_description != old_marketing:
        item.marketing_description_source = "manual" if item.marketing_description else None
        item.marketing_description_updated_at = utcnow()
    sync_public_description(item)
    # 商品資料改了，描述需要重新確認
    if (content_fields or dim_vals) and "description_confirmed" not in data:
        item.description_confirmed = False
    db.commit()
    return item_out(db, item, user, detail=True)


MEDIA_LIMIT = {"photo": 8, "video": 2}


def _check_media_count(item: Item, kind: str) -> None:
    if sum(1 for p in item.photos if p.kind == kind) >= MEDIA_LIMIT[kind]:
        raise HTTPException(400, "已達上傳數量上限")


def _store(area: str, name: str, data: bytes, content_type: str) -> None:
    try:
        get_storage().put(area, name, data, content_type)
    except StorageError as e:
        raise HTTPException(503, f"{e}，請稍後再試") from e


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
    _check_media_count(item, kind)
    if kind == "photo":
        try:
            from PIL import Image
            import io
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
        except Exception:
            raise HTTPException(400, "無法讀取此圖片")
    name = f"{uuid.uuid4().hex}{types[file.content_type]}"
    _store(PHOTOS, name, data, file.content_type)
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
    get_storage().delete(PHOTOS, p.path)
    db.delete(p)
    db.commit()
    db.refresh(item)
    return item_out(db, item, user, detail=True)


class VideoUploadBody(BaseModel):
    content_type: str = Field(max_length=50)
    size: int = Field(ge=1)


class VideoCompleteBody(BaseModel):
    name: str = Field(max_length=80)


@router.post("/items/{item_id}/videos/upload-url")
def video_upload_url(item_id: int, body: VideoUploadBody, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """影片太大，無法經過 Vercel 的函式（單次請求約 4.5 MB）：改由瀏覽器直接上傳到 Supabase Storage。
    本機磁碟模式回傳 direct=false，前端改用一般的 POST /photos 上傳。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    storage = get_storage()
    if not storage.direct_upload:
        return {"direct": False}
    if body.content_type not in VIDEO_TYPES:
        raise HTTPException(400, "檔案格式不支援（影片：MP4/WebM/MOV）")
    if body.size > MAX_VIDEO_BYTES:
        raise HTTPException(400, f"檔案太大（上限 {MAX_VIDEO_BYTES // 1024 // 1024} MB）")
    _check_media_count(item, "video")
    # 檔名綁定商品編號：登記時只接受屬於這件商品的檔名
    name = f"{item.id}-v-{uuid.uuid4().hex}{VIDEO_TYPES[body.content_type]}"
    try:
        url = storage.create_upload_url(PHOTOS, name)
    except StorageError as e:
        raise HTTPException(503, f"{e}，請稍後再試") from e
    return {"direct": True, "name": name, "upload_url": url}


@router.post("/items/{item_id}/videos/complete")
def video_complete(item_id: int, body: VideoCompleteBody, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """瀏覽器直接上傳完成後，確認檔案確實存在、大小在上限內，才登記到商品。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    storage = get_storage()
    exts = "|".join(re.escape(e.lstrip(".")) for e in VIDEO_TYPES.values())
    if not storage.direct_upload or not re.fullmatch(rf"{item.id}-v-[0-9a-f]{{32}}\.({exts})", body.name):
        raise HTTPException(400, "上傳資料不正確，請重新上傳")
    if any(p.path == body.name for p in item.photos):
        return item_out(db, item, user, detail=True)  # 重複送出：已登記過
    _check_media_count(item, "video")
    try:
        size = storage.size(PHOTOS, body.name)
    except StorageError as e:
        raise HTTPException(503, f"{e}，請稍後再試") from e
    if size is None:
        raise HTTPException(400, "找不到上傳的影片，請重新上傳")
    if size > MAX_VIDEO_BYTES:
        storage.delete(PHOTOS, body.name)
        raise HTTPException(400, f"檔案太大（上限 {MAX_VIDEO_BYTES // 1024 // 1024} MB）")
    db.add(ItemPhoto(item_id=item.id, path=body.name, kind="video"))
    item.description_confirmed = False
    db.commit()
    db.refresh(item)
    return item_out(db, item, user, detail=True)


@router.post("/items/{item_id}/ai/analyze")
def ai_analyze(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    names = [p.path for p in item.photos if p.kind == "photo"]
    if not names:
        raise HTTPException(400, "請先上傳至少一張商品照片")
    try:
        images = [NamedImage(b, n) for n, b in ((n, get_storage().get(PHOTOS, n)) for n in names) if b is not None]
    except StorageError as e:
        raise HTTPException(503, f"{e}，請稍後再試") from e
    if not images:
        raise HTTPException(400, "找不到商品照片，請重新上傳")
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


def copy_facts(item: Item) -> dict:
    """生成描述時可以使用的賣家資料（只有這些，不加入其他推測）。"""
    return {"title": item.title, "category": item.category.name if item.category else None,
            "category_slug": item.category.slug if item.category else None,
            "brand": item.brand, "model_number": item.model_number,
            "usage_period": item.usage_period, "seller_condition": item.seller_condition,
            "defects_note": item.defects_note, "has_manual": item.has_manual, "accessories": item.accessories,
            "function_status": item.function_status, "is_electric": item.is_electric,
            "length_cm": item.length_cm, "width_cm": item.width_cm, "height_cm": item.height_cm,
            "listing_type": item.listing_type}


@router.post("/items/{item_id}/ai/describe")
def ai_describe(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    facts = copy_facts(item)
    writer = get_copywriter()
    try:
        res = writer.write(facts)
    except Exception as e:
        log.exception("copywriter failed")
        raise HTTPException(502, f"文案生成暫時無法使用，請手動輸入描述（{type(e).__name__}）")
    db.add(AIAnalysis(item_id=item.id, kind="copy", provider=res.provider, is_demo=res.is_demo,
                      result_json=res.model_dump_json()))
    item.general_description = res.text
    item.description_source = res.provider
    item.description_confirmed = False
    sync_public_description(item)
    db.commit()
    return {**res.model_dump(), "item": item_out(db, item, user, detail=True)}


@router.post("/items/{item_id}/ai/marketing")
def ai_marketing(item_id: int, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """產生行銷口吻描述草稿（選用）。只更新 marketing_description，不會自動改成公開這一則。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    facts = copy_facts(item)
    # 賣家自己寫／改過的一般描述也是賣家提供的資料；範本或 AI 產生的就不重複餵入
    if item.description_source == "manual" and item.general_description.strip():
        facts["seller_description"] = item.general_description.strip()
    try:
        res = get_marketing_copywriter().write(facts)
    except Exception as e:
        log.exception("marketing copywriter failed")
        raise HTTPException(502, f"行銷描述生成暫時無法使用，可改用一般描述或手動輸入（{type(e).__name__}）")
    db.add(AIAnalysis(item_id=item.id, kind="marketing_copy", provider=res.provider, is_demo=res.is_demo,
                      result_json=res.model_dump_json()))
    item.marketing_description = res.text
    item.marketing_description_source = res.provider
    item.marketing_description_updated_at = utcnow()
    item.description_confirmed = False
    sync_public_description(item)
    db.commit()
    return {**res.model_dump(), "item": item_out(db, item, user, detail=True)}


@router.get("/price-suggestion")
def price_suggestion(category_id: Optional[int] = None, item_id: Optional[int] = None,
                     user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """建議售價（規則估算，非 AI）。帶 item_id 時：有填原價就用原價 × 使用年限折價，否則依外觀自評與使用時間調整基準價。"""
    item = own_item(db, item_id, user) if item_id else None
    cid = category_id or (item.category_id if item else None)
    cat = db.get(Category, cid) if cid else None
    if not cat:
        raise HTTPException(404, "類別不存在")
    return pricing.suggest(db, cat, item.seller_condition if item else None, item.usage_period if item else None,
                           exclude_item_id=item.id if item else None,
                           original_price=item.original_price if item else None)


# ---------- 商品尺寸：手動輸入／手機 AR 測量（二選一） ----------
DIM_KEYS = ("length_cm", "width_cm", "height_cm")
METHOD_LABEL = {"manual": "手動輸入", "mobile_ar": "手機 AR 測量", "mobile_photo": "手機相機測量（參考物）",
                "camera": "手機相機測量"}
CAMERA = {"mobile_ar", "mobile_photo"}  # 同屬「手機相機測量」：在測量頁可以改用另一種，確認後才取代原本的結果


def _clear_dims(item: Item, status: str = "not_measured") -> None:
    item.length_cm = item.width_cm = item.height_cm = None
    item.dims_source = None
    item.measured_at = None
    item.measurement_status = status


def _family(method: Optional[str]) -> Optional[str]:
    return "camera" if method in CAMERA else method


def _require_method(item: Item, method: str) -> None:
    """尚未選擇時採用這次的方式；已選另一種方式（手動 ↔ 手機相機）時拒絕，避免兩種方式的數值混用。"""
    if item.measurement_method and _family(item.measurement_method) != _family(method):
        raise HTTPException(409, f"目前選擇的是「{METHOD_LABEL[_family(item.measurement_method)]}」，"
                                 f"請先切換為「{METHOD_LABEL[_family(method)]}」（切換會清除目前的尺寸）")
    if not item.measurement_method:
        _clear_dims(item)
        item.measurement_method = method


def _set_manual_dims(item: Item, vals: dict) -> None:
    # 已有完整的手動尺寸時，可以只改其中一邊；其他情況必須三邊一起送
    if item.measurement_method == "manual" and item.measurement_status == "completed":
        vals = {k: getattr(item, k) for k in DIM_KEYS} | vals
    if set(vals) != set(DIM_KEYS) or any(vals[k] is None for k in DIM_KEYS):
        raise HTTPException(400, "請同時填寫長、寬、高（單位 cm）")
    _require_method(item, "manual")
    item.length_cm, item.width_cm, item.height_cm = (round(float(vals[k]), 1) for k in DIM_KEYS)
    item.dims_source = "manual"
    item.measured_at = None
    item.measurement_status = "completed"


class MethodBody(BaseModel):
    method: Literal["manual", "mobile_ar", "mobile_photo"]


@router.put("/items/{item_id}/dimensions/method")
def choose_measurement_method(item_id: int, body: MethodBody, user: User = Depends(seller_only),
                              db: Session = Depends(get_db)):
    """選擇或切換測量方式。切換時清除原本的尺寸，兩種方式的數值不會同時存在。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    # 手機相機的兩種方式之間切換不清除：要等新的結果確認後才取代
    if _family(item.measurement_method) != _family(body.method):
        had_dims = item.measurement_status == "completed"
        _clear_dims(item)
        item.measurement_method = body.method
        if had_dims:
            item.description_confirmed = False
        db.commit()
    elif item.measurement_method != body.method and item.measurement_status != "completed":
        # 尚未有確認的結果時，可在 AR 測量與對準物（參考物）測量之間直接切換；已完成的結果要等新結果確認後才取代
        item.measurement_method = body.method
        db.commit()
    return item_out(db, item, user, detail=True)


class ManualDims(BaseModel):
    length_cm: float = Field(gt=0, le=500)
    width_cm: float = Field(gt=0, le=500)
    height_cm: float = Field(gt=0, le=500)


@router.put("/items/{item_id}/dimensions/manual")
def save_manual_dims(item_id: int, body: ManualDims, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    item = own_item(db, item_id, user)
    require_draft(item)
    _set_manual_dims(item, body.model_dump())
    item.description_confirmed = False
    db.commit()
    return item_out(db, item, user, detail=True)


class ARSide(BaseModel):
    """單一邊的量測方式與原始點位（公尺，裝置座標），留存供工作人員比對。"""
    method: Literal["hit-test", "vertical-ray"]
    points: list[list[float]] = Field(default_factory=list, max_length=4)


class ARMeasurement(BaseModel):
    length_cm: float = Field(gt=0, le=500)
    width_cm: float = Field(gt=0, le=500)
    height_cm: float = Field(gt=0, le=500)
    device: str = Field(default="", max_length=200)
    sides: dict[Literal["length", "width", "height"], ARSide] = Field(default_factory=dict)


@router.post("/items/{item_id}/ar-measurement")
def save_ar_measurement(item_id: int, body: ARMeasurement, user: User = Depends(seller_only),
                        db: Session = Depends(get_db)):
    """使用者在 AR 畫面按「確認尺寸」後呼叫：三邊都必須是裝置實際量到的值，才設為正式尺寸。
    原始數值與點位留存供工作人員比對。WebXR 不提供誤差資訊，因此不記錄（也不自行估算）可信度。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    _require_method(item, "mobile_ar")
    dims = [round(body.length_cm, 1), round(body.width_cm, 1), round(body.height_cm, 1)]
    db.add(AIAnalysis(item_id=item.id, kind="ar", provider="webxr-hit-test", is_demo=False,
                      result_json=json.dumps({"length_cm": dims[0], "width_cm": dims[1], "height_cm": dims[2],
                                              "device": body.device,
                                              "sides": {k: v.model_dump() for k, v in body.sides.items()}},
                                             ensure_ascii=False)))
    item.length_cm, item.width_cm, item.height_cm = dims
    item.measurement_method = "mobile_ar"   # 手機相機測量中改用 AR 時，記錄實際使用的方式
    item.dims_source = "mobile_ar"
    item.measured_at = utcnow()
    item.measurement_status = "completed"
    item.description_confirmed = False
    db.commit()
    return item_out(db, item, user, detail=True)


class ARFailure(BaseModel):
    reason: Literal["unsupported", "permission", "session_failed", "tracking_lost",
                    "camera_error", "no_reference", "low_light", "unreliable"]
    detail: str = Field(default="", max_length=200)


@router.post("/items/{item_id}/ar-measurement/failed")
def report_ar_failure(item_id: int, body: ARFailure, user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """AR 測量失敗：不寫入任何不完整的數值。已經確認過的尺寸保留不動。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    if item.measurement_method not in CAMERA:
        raise HTTPException(409, "目前沒有選擇手機相機測量")
    if item.measurement_status != "completed":
        _clear_dims(item, status="failed")
    db.add(AIAnalysis(item_id=item.id, kind="ar_failed", provider="webxr-hit-test", is_demo=False,
                      result_json=json.dumps({"reason": body.reason, "detail": body.detail}, ensure_ascii=False)))
    db.commit()
    return item_out(db, item, user, detail=True)


# ---------- 參考物拍照測量 ----------
class PhotoInfo(BaseModel):
    width: int = Field(gt=0, le=6000)
    height: int = Field(gt=0, le=6000)
    corners: list[list[float]] = Field(min_length=4, max_length=4)   # 參考物四角：左上、右上、右下、左下（像素）
    corner_source: Literal["auto", "manual"] = "manual"              # 自動辨識或使用者手動對準


class PhotoSide(BaseModel):
    photo: int = Field(ge=0, le=2)
    points: list[list[float]] = Field(min_length=2, max_length=2)    # 兩個端點（像素）
    cm: float = Field(gt=0, le=500)                                  # 使用者在畫面上看到並確認的數值


class PhotoMeasurement(BaseModel):
    reference: Literal["a4", "card"]
    photos: list[PhotoInfo] = Field(min_length=1, max_length=3)
    sides: dict[Literal["length", "width", "height"], PhotoSide]
    device: str = Field(default="", max_length=200)


@router.post("/items/{item_id}/photo-measurement")
async def save_photo_measurement(item_id: int, payload: str = Form(...), files: list[UploadFile] = File(...),
                                 user: User = Depends(seller_only), db: Session = Depends(get_db)):
    """使用者按「確認並帶回表單」後呼叫：上傳測量照片與點位。後端用參考物四角與端點重新計算，
    與畫面上的數值不符、或不可靠時拒絕；通過後才設為正式尺寸。照片存在非公開資料夾，供工作人員比對。"""
    item = own_item(db, item_id, user)
    require_draft(item)
    try:
        data = PhotoMeasurement.model_validate_json(payload)
    except ValueError as e:
        raise HTTPException(422, f"測量資料格式錯誤：{e}") from e
    if set(data.sides) != {"length", "width", "height"}:
        raise HTTPException(400, "長、寬、高都必須量測")
    if len({s.photo for s in data.sides.values()}) < 2:
        raise HTTPException(400, "不能只用一張照片推算長、寬、高：請另外拍一張不同角度的照片（例如側面）來量另一邊")
    if len(files) != len(data.photos):
        raise HTTPException(400, "照片數量與測量資料不符")
    if any(s.photo >= len(data.photos) for s in data.sides.values()):
        raise HTTPException(400, "測量資料指向不存在的照片")
    used = {s.photo for s in data.sides.values()}
    if used != set(range(len(data.photos))):
        raise HTTPException(400, "每一張上傳的照片都必須用來量測至少一邊")

    from PIL import Image
    import io
    blobs = []
    for f, info in zip(files, data.photos):
        if f.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(400, "測量照片格式不支援（JPG/PNG/WebP）")
        raw = await f.read(MAX_IMAGE_BYTES + 1)
        if len(raw) > MAX_IMAGE_BYTES:
            raise HTTPException(400, f"測量照片太大（上限 {MAX_IMAGE_BYTES // 1024 // 1024} MB）")
        try:
            with Image.open(io.BytesIO(raw)) as im:
                im.verify()
            with Image.open(io.BytesIO(raw)) as im:
                size = im.size
        except Exception:
            raise HTTPException(400, "無法讀取測量照片")
        if size != (info.width, info.height):  # 點位是以這張照片的像素為準
            raise HTTPException(400, "照片尺寸與測量資料不符，請重新拍攝")
        blobs.append((raw, IMAGE_TYPES[f.content_type]))

    results = {}
    for key, side in data.sides.items():
        info = data.photos[side.photo]
        try:
            r = photo_measure.evaluate(info.corners, data.reference, side.points[0], side.points[1], info.width, info.height,
                                       info.corner_source)
        except photo_measure.MeasureError as e:
            raise HTTPException(422, f"{ {'length': '長', 'width': '寬', 'height': '高'}[key]}：{e}") from e
        if abs(r["cm"] - side.cm) > max(0.3, 0.01 * r["cm"]):
            raise HTTPException(422, "畫面上的數值與照片上的點位不符，請重新測量")
        results[key] = {**r, "photo": side.photo, "points": side.points}

    _require_method(item, "mobile_photo")
    names = []
    for raw, ext in blobs:
        name = f"{uuid.uuid4().hex}{ext}"
        _store(MEASURE, name, raw, {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}[ext])
        names.append(name)
    db.add(AIAnalysis(item_id=item.id, kind="photo_measure", provider="reference-homography", is_demo=False,
                      result_json=json.dumps({
                          "reference": data.reference, "device": data.device,
                          "photos": [{"file": n, "width": p.width, "height": p.height, "corners": p.corners,
                                      "corner_source": p.corner_source} for n, p in zip(names, data.photos)],
                          "sides": results}, ensure_ascii=False)))
    item.length_cm, item.width_cm, item.height_cm = (results[k]["cm"] for k in ("length", "width", "height"))
    item.measurement_method = "mobile_photo"
    item.dims_source = "mobile_photo"
    item.measured_at = utcnow()
    item.measurement_status = "completed"
    item.description_confirmed = False
    db.commit()
    out = item_out(db, item, user, detail=True)
    out["photo_measurement"] = {k: {"cm": v["cm"], "error_cm": v["error_cm"]} for k, v in results.items()}
    return out


@router.get("/items/{item_id}/measure-photos/{name}")
def measure_photo(item_id: int, name: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """測量照片只給賣家本人與工作人員、管理員看。"""
    item = db.get(Item, item_id)
    if not item or not (item.seller_id == user.id or has_role(user, "staff") or has_role(user, "admin")):
        raise HTTPException(404, "找不到照片")
    if not re.fullmatch(r"[0-9a-f]{32}\.(jpg|png|webp)", name):
        raise HTTPException(404, "找不到照片")
    owned = db.scalars(select(AIAnalysis.result_json).where(AIAnalysis.item_id == item.id,
                                                             AIAnalysis.kind == "photo_measure")).all()
    if not any(name in r for r in owned):
        raise HTTPException(404, "找不到照片")
    try:
        data = get_storage().get(MEASURE, name)
    except StorageError as e:
        raise HTTPException(503, f"{e}，請稍後再試") from e
    if data is None:
        raise HTTPException(404, "找不到照片")
    media = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[name.rsplit(".", 1)[1]]
    return Response(data, media_type=media, headers={"Cache-Control": "private, max-age=3600"})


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
            "can_resubmit": item.status in (S.REVISION_REQUESTED, S.REVIEW_REJECTED)}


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
