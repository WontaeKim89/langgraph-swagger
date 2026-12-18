"""ORM models (SQLAlchemy 2.0 style)."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Traveler(Base):
    __tablename__ = "travelers"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime]
    bookings: Mapped[list["Booking"]] = relationship(back_populates="traveler")


class Booking(Base):
    __tablename__ = "bookings"
    id: Mapped[int] = mapped_column(primary_key=True)
    traveler_id: Mapped[int] = mapped_column(ForeignKey("travelers.id"))
    kind: Mapped[str] = mapped_column(String(16))
    route: Mapped[str | None] = mapped_column(String(32))
    hotel_code: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    amount: Mapped[Decimal | None]
    refundable: Mapped[bool] = mapped_column(default=True)
    booked_at: Mapped[datetime | None]
    traveler: Mapped[Traveler] = relationship(back_populates="bookings")


class RefundRequest(Base):
    __tablename__ = "refund_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    approved_by: Mapped[str | None] = mapped_column(String(80))
    requested_at: Mapped[datetime | None]
