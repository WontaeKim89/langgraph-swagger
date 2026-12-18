"""Data access used by the graph's tools and nodes."""
import os

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from travel_agent.db.models import Booking, RefundRequest

engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)


def list_bookings(traveler_id: int) -> list[Booking]:
    with Session(engine) as s:
        return list(s.scalars(select(Booking).where(Booking.traveler_id == traveler_id)))


def create_refund(booking_id: int, reason: str) -> int:
    with Session(engine) as s:
        r = RefundRequest(booking_id=booking_id, reason=reason, status="pending")
        s.add(r)
        s.commit()
        return r.id


def cached_fare(route: str):
    with engine.connect() as c:
        return c.execute(text("SELECT price, quoted_at FROM fare_quotes WHERE route = :r ORDER BY quoted_at DESC LIMIT 1"), {"r": route}).first()


def save_fare(route: str, cabin: str, price) -> None:
    with engine.begin() as c:
        c.execute(text("INSERT INTO fare_quotes (route, cabin, price, quoted_at) VALUES (:r, :c, :p, now())"), {"r": route, "c": cabin, "p": price})
