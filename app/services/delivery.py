"""DeliveryService – датум, термин, изработка и пакување."""
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import today
from ..models import STATUS_CREATED, Delivery, Order, Product

DAILY_CAPACITY = 12          # колку нарачки кујната може да направи во еден ден
SLOT_CAPACITY = 5            # колку пратки курирот носи во еден термин
SLOTS = ["10–12", "14–16", "16–18"]
DAYS_AHEAD = 14
DELIVERY_PRICE = 150
THERMAL_PACKAGING_PRICE = 80  # Термо-пакување за производи на ≤ 8 °C
GIFT_WRAP_PRICE = 100         # Пакување за подарок
SLOT_END_HOUR = {"10–12": 12, "14–16": 16, "16–18": 18}


def production_date(delivery_date: date) -> date:
    """Изработката се закажува ден пред доставата."""
    return delivery_date - timedelta(days=1)


def _orders_on(db: Session, d: date, slot: str | None = None) -> int:
    q = select(func.count(Delivery.id)).join(Order).where(Delivery.date == d, Order.status != STATUS_CREATED)
    if slot:
        q = q.where(Delivery.slot == slot)
    return db.execute(q).scalar_one()


def available_dates(db: Session) -> list[dict]:
    """Календар: најрано задутре (изработката е ден пред тоа), DAYS_AHEAD дена напред."""
    start = today() + timedelta(days=2)
    days = []
    for i in range(DAYS_AHEAD):
        d = start + timedelta(days=i)
        taken = _orders_on(db, d)
        days.append({"date": d, "full": taken >= DAILY_CAPACITY, "left": max(DAILY_CAPACITY - taken, 0)})
    return days


def available_slots(db: Session, d: date) -> list[dict]:
    return [{"slot": s, "full": _orders_on(db, d, s) >= SLOT_CAPACITY} for s in SLOTS]


def is_bookable(db: Session, d: date, slot: str) -> bool:
    if d < today() + timedelta(days=2) or slot not in SLOTS:
        return False
    if _orders_on(db, d) >= DAILY_CAPACITY:
        return False
    return _orders_on(db, d, slot) < SLOT_CAPACITY


def needs_thermal(products: list[Product]) -> bool:
    return any(p.needs_cold for p in products)


def is_late(delivery: Delivery) -> bool:
    if not delivery.delivered_at:
        return False
    end = SLOT_END_HOUR.get(delivery.slot, 18)
    return delivery.delivered_at.date() > delivery.date or (
        delivery.delivered_at.date() == delivery.date and delivery.delivered_at.hour >= end
    )
