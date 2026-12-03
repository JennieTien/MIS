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
    PENDING = "pending_inspection"
    STORED = "stored"
    AVAILABLE = "available"
    RESERVED = "reserved"
    SOLD = "sold"
    PICKED_UP = "picked_up"
    REJECTED = "rejected"
    DONATION = "donation"
    CANCELLED = "cancelled"

    PUBLIC = {AVAILABLE, RESERVED, SOLD, PICKED_UP}
    IN_WAREHOUSE = {STORED, AVAILABLE, RESERVED}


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
    status: Mapped[str] = mapped_column(String(30), default=ItemStatus.DRAFT, index=True)

    # 尺寸（cm）與來源：ar / manual / staff。沒有量測結果時保持 NULL，不顯示虛構數據
    length_cm: Mapped[Optional[float]] = mapped_column(Float)
    width_cm: Mapped[Optional[float]] = mapped_column(Float)
    height_cm: Mapped[Optional[float]] = mapped_column(Float)
    dims_source: Mapped[Optional[str]] = mapped_column(String(10))  # ar / ar_edited / manual / staff

    seller_condition: Mapped[Optional[int]] = mapped_column(Integer)   # 賣家自評 1-5
    usage_period: Mapped[Optional[str]] = mapped_column(String(20))    # lt1 / 1to2 / gt2
    has_manual: Mapped[Optional[bool]] = mapped_column(Boolean)
    accessories: Mapped[Optional[str]] = mapped_column(String(10))     # full / partial / none
    function_status: Mapped[Optional[str]] = mapped_column(String(20)) # normal / partial / not_tested（賣家申報）
    defects_note: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    description_source: Mapped[Optional[str]] = mapped_column(String(30))  # template / claude / manual
    description_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)

    # Staff 品管結果
    grade: Mapped[Optional[str]] = mapped_column(String(2))  # A / B / C
    function_test: Mapped[str] = mapped_column(String(20), default="not_tested")  # passed / failed / not_tested / not_applicable
    storage_slot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("storage_slots.id"))
    planned_slot_id: Mapped[Optional[int]] = mapped_column(ForeignKey("storage_slots.id"))
    stored_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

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
        CheckConstraint("status IN ('draft','pending_inspection','stored','available','reserved','sold','picked_up',"
                        "'rejected','donation','cancelled')", name="ck_item_status"),
        CheckConstraint("(length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0) "
                        "AND (height_cm IS NULL OR height_cm > 0)", name="ck_item_dims_positive"),
        CheckConstraint("seller_condition IS NULL OR seller_condition BETWEEN 1 AND 5", name="ck_item_seller_condition"),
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
    action: Mapped[str] = mapped_column(String(50))
    item_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    from_status: Mapped[Optional[str]] = mapped_column(String(30))
    to_status: Mapped[Optional[str]] = mapped_column(String(30))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
