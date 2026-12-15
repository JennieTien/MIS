from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---- 商品狀態 ----
class ItemStatus:
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"          # 賣家已送審，等待 Reviewer 人工審核（不公開、不可預訂、沒有入庫 QR）
    REVISION_REQUESTED = "revision_requested"  # Reviewer 要求補件，賣家修改後重新送審
    REVIEW_REJECTED = "review_rejected"        # Reviewer 不同意上架（與品管未通過的 rejected 不同）
    LISTED = "listed"          # Approved / Awaiting Check-in：審核通過、已公開可預訂、已產生入庫 QR Code，尚未入庫
    STORED = "stored"          # 已確認放入倉庫儲位，等待人工品管（品管通過後才變成 available）
    AVAILABLE = "available"
    RESERVED = "reserved"      # 已被預訂；是否已入庫另看庫存紀錄（審核通過即可預訂，不代表已入庫）
    SOLD = "sold"
    PICKED_UP = "picked_up"
    REJECTED = "rejected"      # 人工品管未通過
    DONATION = "donation"
    CANCELLED = "cancelled"

    REVIEW = {PENDING_REVIEW, REVISION_REQUESTED, REVIEW_REJECTED}
    EDITABLE = {DRAFT, REVISION_REQUESTED, REVIEW_REJECTED}  # 賣家可以修改商品資料的狀態（審核未通過也能修正後重新送審）
    RESERVABLE = {LISTED, STORED, AVAILABLE}          # 買家可以線上預訂的狀態
    PUBLIC = {LISTED, STORED, AVAILABLE, RESERVED, SOLD, PICKED_UP}
    # 「可能」在倉庫中的狀態：RESERVED 可能尚未入庫，需另看 storage_slot_id／庫存紀錄
    IN_WAREHOUSE = {STORED, AVAILABLE, RESERVED}


ITEM_STATUS_CHECK = ("status IN ('draft','pending_review','revision_requested','review_rejected','listed','stored',"
                     "'available','reserved','sold','picked_up','rejected','donation','cancelled')")


class ResStatus:
    ACTIVE = "active"            # 已預訂，待取貨
    HANDED_OVER = "handed_over"  # Staff 已交付，待買家確認收貨
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"
    OPEN = (ACTIVE, HANDED_OVER)  # 佔用預訂額度的狀態


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    roles: Mapped[str] = mapped_column(String(100), default="buyer,seller")  # buyer,seller,staff,admin
    dorm_area: Mapped[Optional[str]] = mapped_column(String(10))  # 山上 / 山下
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def role_set(self) -> set[str]:
        return {r for r in self.roles.split(",") if r}


class EmailCode(Base):
    __tablename__ = "email_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), index=True)
    code_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    user: Mapped[User] = relationship()


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class CartRentalSettings(Base):
    """大型商品推車租借提醒設定（只有一筆，id = 1），由 Admin Dashboard 修改。
    門檻留空＝不使用該條件；租借地點留空＝前台只顯示預設訊息（向宿舍服務台登記借用）。"""
    __tablename__ = "cart_rental_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_dimension_threshold_cm: Mapped[Optional[float]] = mapped_column(Float)   # 任一邊 > 此值 → 大型商品
    volume_threshold_cm3: Mapped[Optional[float]] = mapped_column(Float)         # 長×寬×高 > 此值 → 大型商品
    rental_location_name: Mapped[str] = mapped_column(String(100), default="")
    rental_location_address: Mapped[str] = mapped_column(String(200), default="")
    rental_method: Mapped[str] = mapped_column(Text, default="")
    opening_hours: Mapped[str] = mapped_column(String(200), default="")
    rental_notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    __table_args__ = (
        CheckConstraint("max_dimension_threshold_cm IS NULL OR max_dimension_threshold_cm > 0", name="ck_cart_max_dim"),
        CheckConstraint("volume_threshold_cm3 IS NULL OR volume_threshold_cm3 > 0", name="ck_cart_volume"),
    )


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    is_electric: Mapped[bool] = mapped_column(Boolean, default=False)
    section: Mapped[str] = mapped_column(String(20), default="daily")  # appliance（大型家電）/ daily（生活用品）
    reference_price: Mapped[Optional[int]] = mapped_column(Integer)  # Admin 設定的參考價
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class StorageSlot(Base):
    __tablename__ = "storage_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)   # 例：UP-A-03
    zone: Mapped[str] = mapped_column(String(10))                # 山上 / 山下
    area: Mapped[str] = mapped_column(String(50))                # 例：山上地下室 A 區
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(100), default="")
    brand: Mapped[str] = mapped_column(String(60), default="")         # 賣家填寫（可套用 AI 辨識建議）
    model_number: Mapped[str] = mapped_column(String(60), default="")  # 賣家填寫（可套用 AI 辨識建議）
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"))
    listing_type: Mapped[str] = mapped_column(String(10), default="sell")  # sell / donate
    price: Mapped[int] = mapped_column(Integer, default=0)
    # 賣家自填的商品原價（NT$，選填）。有填時建議價改用「原價 × 使用年限折價」，見 services/pricing.py
    original_price: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default=ItemStatus.DRAFT, index=True)

    # 尺寸（cm）與來源：ar / manual / staff。沒有量測結果時保持 NULL，不顯示虛構數據
    length_cm: Mapped[Optional[float]] = mapped_column(Float)
    width_cm: Mapped[Optional[float]] = mapped_column(Float)
    height_cm: Mapped[Optional[float]] = mapped_column(Float)
    # 目前尺寸數值的來源：manual（手動輸入）/ mobile_ar（手機 AR）/ mobile_photo（參考物拍照）/ staff（品管時工作人員實測）
    dims_source: Mapped[Optional[str]] = mapped_column(String(20))
    # 賣家選擇的測量方式（二選一）與狀態。只有「completed」的尺寸是正式商品尺寸。
    measurement_method: Mapped[Optional[str]] = mapped_column(String(20))   # manual / mobile_ar / mobile_photo
    measurement_status: Mapped[str] = mapped_column(String(15), default="not_measured", server_default="not_measured")
    measured_at: Mapped[Optional[datetime]] = mapped_column(DateTime)       # 手機 AR 測量完成並確認的時間（手動輸入為 NULL）

    seller_condition: Mapped[Optional[int]] = mapped_column(Integer)   # 賣家自評 1-5
    usage_period: Mapped[Optional[str]] = mapped_column(String(20))    # lt1 / 1to2 / gt2
    has_manual: Mapped[Optional[bool]] = mapped_column(Boolean)
    accessories: Mapped[Optional[str]] = mapped_column(String(10))     # full / partial / none
    function_status: Mapped[Optional[str]] = mapped_column(String(20)) # normal / partial / not_tested（賣家申報）
    defects_note: Mapped[str] = mapped_column(Text, default="")
    # 正式公開的描述（Marketplace、搜尋、審核都看這一欄）＝ 賣家選擇並確認的那一則：
    # description_type = general → general_description；marketing → marketing_description
    description: Mapped[str] = mapped_column(Text, default="")
    description_source: Mapped[Optional[str]] = mapped_column(String(30))  # 一般描述的來源：template / claude / manual
    description_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    general_description: Mapped[str] = mapped_column(Text, default="", server_default="")      # AI／範本一般描述（客觀）
    marketing_description: Mapped[str] = mapped_column(Text, default="", server_default="")    # AI 行銷口吻描述（選用）
    marketing_description_source: Mapped[Optional[str]] = mapped_column(String(30))  # template-marketing / claude-… / manual
    marketing_description_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    description_type: Mapped[str] = mapped_column(String(10), default="general", server_default="general")

    # Staff 品管結果
    grade: Mapped[Optional[str]] = mapped_column(String(2))  # A / B / C
    function_test: Mapped[str] = mapped_column(String(20), default="not_tested")  # passed / failed / not_tested / not_applicable
    storage_slot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("storage_slots.id"))
    planned_slot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("storage_slots.id"))  # 舊版預約入庫流程使用，已停用
    stored_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    listed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)  # 按下 Publish Listing 的時間

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    seller: Mapped[User] = relationship(foreign_keys=[seller_id])
    category: Mapped[Optional[Category]] = relationship()
    storage_slot: Mapped[Optional[StorageSlot]] = relationship(foreign_keys=[storage_slot_id])
    planned_slot: Mapped[Optional[StorageSlot]] = relationship(foreign_keys=[planned_slot_id])
    photos: Mapped[list["ItemPhoto"]] = relationship(back_populates="item", order_by="ItemPhoto.id", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("listing_type IN ('sell','donate')", name="ck_item_listing_type"),
        CheckConstraint("price >= 0 AND (listing_type = 'sell' OR price = 0)", name="ck_item_price"),
        CheckConstraint(ITEM_STATUS_CHECK, name="ck_item_status"),
        CheckConstraint("(length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0) "
                        "AND (height_cm IS NULL OR height_cm > 0)", name="ck_item_dims_positive"),
        CheckConstraint("seller_condition IS NULL OR seller_condition BETWEEN 1 AND 5", name="ck_item_seller_condition"),
        CheckConstraint("description_type IN ('general','marketing')", name="ck_item_description_type"),
        # 尺寸測量：方式只能二選一；長寬高必須同時存在或同時為空，且只有三邊齊全才算完成
        CheckConstraint("measurement_method IS NULL OR measurement_method IN ('manual','mobile_ar','mobile_photo')",
                        name="ck_item_measurement_method"),
        CheckConstraint("measurement_status IN ('not_measured','completed','failed')", name="ck_item_measurement_status"),
        CheckConstraint("(measurement_status = 'completed') = "
                        "(length_cm IS NOT NULL AND width_cm IS NOT NULL AND height_cm IS NOT NULL)",
                        name="ck_item_measurement_dims"),
        CheckConstraint("measurement_method IS NULL OR measurement_method <> 'manual' OR measured_at IS NULL",
                        name="ck_item_measurement_manual_time"),
        # 同一儲位只能放一件仍在倉庫中的商品
        Index("uq_item_slot_in_use", "storage_slot_id", unique=True,
              sqlite_where=text("storage_slot_id IS NOT NULL AND status IN ('stored','available','reserved')"),
              postgresql_where=text("storage_slot_id IS NOT NULL AND status IN ('stored','available','reserved')")),
    )

    @property
    def is_electric(self) -> bool:
        return bool(self.category and self.category.is_electric)


class ItemPhoto(Base):
    __tablename__ = "item_photos"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    path: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10), default="photo")  # photo / video
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    item: Mapped[Item] = relationship(back_populates="photos")


class AIAnalysis(Base):
    __tablename__ = "ai_analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # vision / copy
    provider: Mapped[str] = mapped_column(String(50))
    is_demo: Mapped[bool] = mapped_column(Boolean)
    result_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Inspection(Base):
    __tablename__ = "inspections"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    length_cm: Mapped[Optional[float]] = mapped_column(Float)
    width_cm: Mapped[Optional[float]] = mapped_column(Float)
    height_cm: Mapped[Optional[float]] = mapped_column(Float)
    photos_match: Mapped[bool] = mapped_column(Boolean, default=True)
    function_test: Mapped[str] = mapped_column(String(20))
    test_notes: Mapped[str] = mapped_column(Text, default="")
    grade: Mapped[Optional[str]] = mapped_column(String(2))
    result: Mapped[str] = mapped_column(String(10))  # pass / fail
    notes: Mapped[str] = mapped_column(Text, default="")
    suggestion: Mapped[Optional[str]] = mapped_column(String(20))  # donate / recycle / return
    storage_slot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("storage_slots.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    staff: Mapped[User] = relationship()


class DropoffSlot(Base):
    """舊版「預約入庫時段」流程（已停用，改為 QR Code 入庫報到）。資料表保留供查詢歷史紀錄。"""
    __tablename__ = "dropoff_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    dorm_area: Mapped[str] = mapped_column(String(10))
    date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))
    capacity: Mapped[int] = mapped_column(Integer, default=30)
    __table_args__ = (CheckConstraint("capacity > 0", name="ck_dropoff_slots_capacity"),)
    location: Mapped[str] = mapped_column(String(100), default="")


class DropoffAppointment(Base):
    """舊版入庫預約（已停用）。"""
    __tablename__ = "dropoff_appointments"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    slot_id: Mapped[int] = mapped_column(ForeignKey("dropoff_slots.id"))
    status: Mapped[str] = mapped_column(String(20), default="booked")  # booked / checked_in / cancelled
    checked_in_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    checked_in_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    slot: Mapped[DropoffSlot] = relationship()
    item: Mapped[Item] = relationship()

    __table_args__ = (
        CheckConstraint("status IN ('booked','checked_in','cancelled')", name="ck_dropoff_status"),
        Index("uq_dropoff_item_open", "item_id", unique=True,
              sqlite_where=text("status IN ('booked','checked_in')"),
              postgresql_where=text("status IN ('booked','checked_in')")),
    )


class OpenDaySlot(Base):
    __tablename__ = "openday_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))
    capacity: Mapped[int] = mapped_column(Integer, default=40)
    __table_args__ = (CheckConstraint("capacity > 0", name="ck_openday_slots_capacity"),)
    location: Mapped[str] = mapped_column(String(100), default="")


class Reservation(Base):
    __tablename__ = "reservations"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default=ResStatus.ACTIVE)
    pickup_slot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("openday_slots.id"))
    channel: Mapped[str] = mapped_column(String(10), default="online")  # online / walkin
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    handed_over_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    handed_over_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    cancel_reason: Mapped[str] = mapped_column(String(200), default="")

    item: Mapped[Item] = relationship()
    buyer: Mapped[User] = relationship(foreign_keys=[buyer_id])
    pickup_slot: Mapped[Optional[OpenDaySlot]] = relationship()

    __table_args__ = (
        CheckConstraint("status IN ('active','handed_over','completed','cancelled','no_show')", name="ck_reservation_status"),
        CheckConstraint("channel IN ('online','walkin')", name="ck_reservation_channel"),
        # 資料庫層級保證：同一件商品只能有一筆有效預訂
        Index("uq_reservation_item_open", "item_id", unique=True,
              sqlite_where=text("status IN ('active','handed_over')"),
              postgresql_where=text("status IN ('active','handed_over')")),
    )


class QRToken(Base):
    __tablename__ = "qr_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    purpose: Mapped[str] = mapped_column(String(10))  # dropoff / pickup
    ref_id: Mapped[int] = mapped_column(Integer)       # appointment id / reservation id
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(10), default="active")  # active / used / revoked
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    used_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        CheckConstraint("purpose IN ('dropoff','pickup')", name="ck_qr_purpose"),
        CheckConstraint("status IN ('active','used','revoked')", name="ck_qr_status"),
    )


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), index=True)  # NULL = 全體廣播
    title: Mapped[str] = mapped_column(String(100))
    body: Mapped[str] = mapped_column(Text, default="")
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ReminderLog(Base):
    """自動提醒的發送紀錄：同一個 (kind, ref_key) 只會發送一次，排程重複執行也不會重複通知。"""
    __tablename__ = "reminder_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))
    ref_key: Mapped[str] = mapped_column(String(120))
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))  # NULL = 全體廣播
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("uq_reminder_kind_key", "kind", "ref_key", unique=True),)


class MockPayment(Base):
    """尚未串接真實金流：只記錄模擬款項，不代表已實際付款或撥款。

    status：mock_paid（模擬付款）、mock_refunded（訂單取消後模擬退款）、mock_recorded（Phase 4 以前的舊紀錄）
    method：online_mock（買家在平台按「模擬付款」）、onsite_mock（Open Day 工作人員登記現場收款）、legacy
    """
    __tablename__ = "mock_payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("reservations.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="mock_paid")
    method: Mapped[str] = mapped_column(String(20), default="legacy")
    payer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(String(200), default="模擬紀錄：未進行真實付款或撥款")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    refunded_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    reservation: Mapped["Reservation"] = relationship()

    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_payment_amount"),
        # 同一筆訂單只能有一筆有效（未退款）的模擬付款
        Index("uq_payment_reservation_paid", "reservation_id", unique=True,
              sqlite_where=text("status IN ('mock_paid','mock_recorded')"),
              postgresql_where=text("status IN ('mock_paid','mock_recorded')")),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    actor_label: Mapped[str] = mapped_column(String(60), default="")  # 非使用者帳號的操作者，例如 reviewer:<共用帳號>
    action: Mapped[str] = mapped_column(String(50))
    item_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    from_status: Mapped[Optional[str]] = mapped_column(String(30))
    to_status: Mapped[Optional[str]] = mapped_column(String(30))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---- 倉庫 QR Code 入庫報到 ----
class CheckinToken(Base):
    """入庫 QR Code。只有 Reviewer 按下 Approve Listing、後端確認審核成功後才會產生，綁定 Listing ID 與 Seller ID。

    QR Code 內容只有 `DX1:checkin:<token>`，token 為 secrets.token_urlsafe 產生的隨機字串，
    不含任何個人資料；後端以 token 查回商品與賣家再驗證。
    status：active（可使用）、used（已報到，不可再次使用）、revoked（商品下架／退回草稿後作廢）
    """
    __tablename__ = "checkin_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    review_id: Mapped[Optional[int]] = mapped_column(ForeignKey("product_reviews.id"))  # 核准這次上架的審核紀錄
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    __table_args__ = (
        CheckConstraint("status IN ('active','used','revoked')", name="ck_checkin_token_status"),
        # 每件商品同時只有一張有效的入庫 QR Code
        Index("uq_checkin_token_item_active", "item_id", unique=True,
              sqlite_where=text("status = 'active'"), postgresql_where=text("status = 'active'")),
    )


class WarehouseCheckinRecord(Base):
    """掃描 QR Code 報到的紀錄。掃描成功只代表「賣家已帶商品到場報到」，
    需由工作人員確認商品已實際放入儲位（confirmed）後，商品才正式變成 Stored。

    status：arrived（已報到、閘門已開，待確認交付）、confirmed（已確認放入儲位）、
            cancelled（工作人員確認未實際交付；商品維持 Listed，並重新發給賣家新的 QR Code）
    """
    __tablename__ = "warehouse_checkin_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    token_id: Mapped[int] = mapped_column(ForeignKey("checkin_tokens.id"), unique=True)  # 一張 QR 只能報到一次
    gate_id: Mapped[str] = mapped_column(String(30), default="")
    status: Mapped[str] = mapped_column(String(10), default="arrived")
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    scanned_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))  # 操作報到機／掃描器的帳號
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    confirmed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    storage_slot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("storage_slots.id"))
    note: Mapped[str] = mapped_column(String(200), default="")

    item: Mapped[Item] = relationship()
    storage_slot: Mapped[Optional[StorageSlot]] = relationship()

    __table_args__ = (
        CheckConstraint("status IN ('arrived','confirmed','cancelled')", name="ck_checkin_record_status"),
        # 同一件商品同時只能有一筆「已報到、待確認」的紀錄
        Index("uq_checkin_record_item_arrived", "item_id", unique=True,
              sqlite_where=text("status = 'arrived'"), postgresql_where=text("status = 'arrived'")),
    )


class WarehouseInventory(Base):
    """倉庫庫存紀錄：工作人員確認商品放入儲位時建立（入庫時間、商品、賣家、儲位）。
    商品離開倉庫（交付買家、品管未通過移出、管理員取消）時標記 released，保留歷史。"""
    __tablename__ = "warehouse_inventory"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    checkin_record_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouse_checkin_records.id"), unique=True)
    storage_slot_id: Mapped[int] = mapped_column(ForeignKey("storage_slots.id"))
    status: Mapped[str] = mapped_column(String(10), default="in_stock")
    stored_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    stored_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    released_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    release_reason: Mapped[str] = mapped_column(String(50), default="")

    storage_slot: Mapped[StorageSlot] = relationship()

    __table_args__ = (
        CheckConstraint("status IN ('in_stock','released')", name="ck_inventory_status"),
        Index("uq_inventory_item_in_stock", "item_id", unique=True,
              sqlite_where=text("status = 'in_stock'"), postgresql_where=text("status = 'in_stock'")),
        Index("uq_inventory_slot_in_stock", "storage_slot_id", unique=True,
              sqlite_where=text("status = 'in_stock'"), postgresql_where=text("status = 'in_stock'")),
    )


class GateAccessLog(Base):
    """每一次掃描的紀錄（成功或失敗都記錄）。opened 表示閘門控制器回報已開啟；
    controller 記錄使用的控制器（mock = 模擬閘門 Demo，未連接實體設備）。"""
    __tablename__ = "gate_access_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    gate_id: Mapped[str] = mapped_column(String(30), default="")
    result: Mapped[str] = mapped_column(String(10))  # granted / denied
    reason: Mapped[str] = mapped_column(String(200), default="")
    token_id: Mapped[Optional[int]] = mapped_column(ForeignKey("checkin_tokens.id"))
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("items.id"), index=True)
    seller_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    checkin_record_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouse_checkin_records.id"))
    controller: Mapped[str] = mapped_column(String(20), default="mock")
    opened: Mapped[bool] = mapped_column(Boolean, default=False)
    scanned_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    __table_args__ = (
        CheckConstraint("result IN ('granted','denied')", name="ck_gate_result"),
        # 閘門只能在驗證成功後開啟
        CheckConstraint("opened = false OR result = 'granted'", name="ck_gate_open_only_granted"),
    )


# ---- 商品上架人工審核（Reviewer） ----
class ProductReview(Base):
    """每一次送審（含重新送審）一筆。status：pending（待審核）、approved、rejected、revision_requested、
    withdrawn（賣家／管理員在審核前取消刊登）。

    Reviewer 使用共用帳號：reviewer_account 只記錄「共用審核帳號」名稱，不代表實際操作人員的個別身分。
    snapshot_json 保存送審當下的商品資料，用來產生歷史修改紀錄。"""
    __tablename__ = "product_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    round: Mapped[int] = mapped_column(Integer, default=1)            # 第幾次送審
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    seller_note: Mapped[str] = mapped_column(Text, default="")         # 賣家補充說明
    snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    reviewer_account: Mapped[Optional[str]] = mapped_column(String(60))
    comment: Mapped[str] = mapped_column(Text, default="")             # 拒絕原因／補件要求／核准備註
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)   # 送審時間
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    item: Mapped[Item] = relationship()

    __table_args__ = (
        CheckConstraint("status IN ('pending','approved','rejected','revision_requested','withdrawn')",
                        name="ck_review_status"),
        # 審核結果一定要有審核帳號與審核時間
        CheckConstraint("status NOT IN ('approved','rejected','revision_requested') OR "
                        "(reviewer_account IS NOT NULL AND reviewed_at IS NOT NULL)", name="ck_review_decided_by"),
        # 拒絕與要求補件必須填寫原因
        CheckConstraint("status NOT IN ('rejected','revision_requested') OR length(trim(comment)) > 0",
                        name="ck_review_comment_required"),
        # 同一件商品同時只能有一筆待審核申請：防止重複送審、重複審核
        Index("uq_review_item_pending", "item_id", unique=True,
              sqlite_where=text("status = 'pending'"), postgresql_where=text("status = 'pending'")),
    )


class ReviewHistory(Base):
    """完整審核歷史：送審、重新送審、核准、拒絕、要求補件、產生入庫 QR、取消。只新增不修改。"""
    __tablename__ = "review_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    review_id: Mapped[Optional[int]] = mapped_column(ForeignKey("product_reviews.id"))
    action: Mapped[str] = mapped_column(String(30))
    actor_role: Mapped[str] = mapped_column(String(10))   # seller / reviewer / admin / system
    actor_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))  # 賣家或管理員
    actor_account: Mapped[Optional[str]] = mapped_column(String(60))              # 共用審核帳號
    from_status: Mapped[Optional[str]] = mapped_column(String(30))
    to_status: Mapped[Optional[str]] = mapped_column(String(30))
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    __table_args__ = (
        CheckConstraint("actor_role IN ('seller','reviewer','admin','system')", name="ck_review_history_role"),
    )


class ReviewConversation(Base):
    """賣家與審核員針對單一刊登申請的對話（每件商品一個）。"""
    __tablename__ = "review_conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), unique=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    item: Mapped[Item] = relationship()


class ReviewMessage(Base):
    """私訊內容。賣家訊息記錄 sender_user_id；審核員訊息只記錄共用審核帳號（sender_account）。
    read_at：對方讀取的時間（未讀數量以此計算）。"""
    __tablename__ = "review_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("review_conversations.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    sender_role: Mapped[str] = mapped_column(String(10))
    sender_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    sender_account: Mapped[Optional[str]] = mapped_column(String(60))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    __table_args__ = (
        CheckConstraint("(sender_role = 'seller' AND sender_user_id IS NOT NULL) OR "
                        "(sender_role = 'reviewer' AND sender_account IS NOT NULL)", name="ck_review_message_sender"),
        CheckConstraint("length(trim(body)) > 0", name="ck_review_message_body"),
    )


class ReviewerNotification(Base):
    """給審核員的通知（新的待審核商品、賣家重新送審、賣家來訊）。審核員不是一般使用者，
    因此不使用 notifications 資料表，避免與一般使用者的全體廣播混在一起。"""
    __tablename__ = "reviewer_notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("items.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))   # new_submission / resubmission / message
    title: Mapped[str] = mapped_column(String(100))
    body: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class ReviewerSession(Base):
    """審核員登入 Session。瀏覽器只拿到 HttpOnly Cookie 中的隨機 token，資料庫只存雜湊值。
    credential_fp 是目前帳密設定的指紋：管理者更換帳號或密碼後，既有 Session 全部失效。"""
    __tablename__ = "reviewer_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    account: Mapped[str] = mapped_column(String(60))
    credential_fp: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class ReviewerLoginAttempt(Base):
    """審核員登入嘗試紀錄（成功與失敗），用來限制暴力破解。"""
    __tablename__ = "reviewer_login_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    ip: Mapped[str] = mapped_column(String(64), index=True)
    account: Mapped[str] = mapped_column(String(60), default="")
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
