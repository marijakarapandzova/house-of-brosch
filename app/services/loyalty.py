"""LoyaltyService – лични купони според дрвото на одлуки од ДЗ2 („Процес за попусти за лојални купувачи“).

    Мигриран купувач што прв пат ја презема сметката → „Добредојде назад“ 15 %, 30 дена
    Редовен купувач (2 или повеќе платени нарачки)   → „лојалност“ 10 %, или 15 % ако празникот е за ≤ 14 дена
    Инаку                                            → без купон
Најмногу еден активен купон за лојалност по купувач; „Добредојде назад“ се добива еднаш.
"""
import secrets
from datetime import timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import today
from ..models import STATUS_CREATED, Coupon, Order, Product, User

KIND_WELCOME = "добредојде назад"
KIND_LOYALTY = "лојалност"
REGULAR_AFTER_ORDERS = 2
HOLIDAY_WINDOW_DAYS = 14
VALID_DAYS = 30


def paid_orders(db: Session, user: User) -> int:
    return db.execute(select(func.count(Order.id)).where(Order.user_id == user.id, Order.status != STATUS_CREATED)).scalar_one()


def holiday_soon(db: Session) -> Optional[Product]:
    """Лимитирано издание чиј празник е за најмногу 14 дена."""
    return db.execute(
        select(Product).where(Product.limited.is_(True), Product.active.is_(True), Product.available_until >= today(),
                              Product.available_until <= today() + timedelta(days=HOLIDAY_WINDOW_DAYS))
        .order_by(Product.available_until)
    ).scalars().first()


def _new_coupon(db: Session, user: User, prefix: str, kind: str, value: int) -> Coupon:
    coupon = Coupon(code=f"{prefix}-{secrets.token_hex(3).upper()}", discount_type="percent", value=value,
                    valid_until=today() + timedelta(days=VALID_DAYS), max_uses=1, kind=kind, user_id=user.id)
    db.add(coupon)
    db.commit()
    return coupon


def issue_coupon(db: Session, user: Optional[User]) -> Optional[Coupon]:
    """Го поминува дрвото на одлуки и враќа нов личен купон, или None ако не следува купон."""
    if not user:
        return None
    if user.user_type == "мигриран":
        had_welcome = db.execute(select(Coupon.id).where(Coupon.user_id == user.id, Coupon.kind == KIND_WELCOME)).first()
        if not had_welcome:
            return _new_coupon(db, user, "DOBREDOJDE", KIND_WELCOME, 15)
    if paid_orders(db, user) >= REGULAR_AFTER_ORDERS:
        active = db.execute(select(Coupon.id).where(Coupon.user_id == user.id, Coupon.kind == KIND_LOYALTY,
                                                    Coupon.valid_until >= today())).first()
        if not active:
            return _new_coupon(db, user, "LOJALNOST", KIND_LOYALTY, 15 if holiday_soon(db) else 10)
    return None
