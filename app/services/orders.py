"""OrderService – креирање нарачка од кошничката (заедничко за HTML страницата и REST API-то)."""
import secrets
from datetime import date
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import now
from ..models import STATUS_CREATED, Address, Cart, Delivery, Order, OrderItem, User
from . import auth
from . import delivery as delivery_service
from .payments import check_coupon


class OrderError(Exception):
    """Нарачката не може да се креира (празна кошничка, зафатен термин, невалиден купон…)."""


def resolve_customer(db: Session, user: Optional[User], name: str, email: str, phone: str = "") -> User:
    """Најавен купувач или гостин. Гостинот се препознава по е-пошта (мигрираните се поврзуваат автоматски)."""
    if user:
        return user
    if not email.strip():
        raise OrderError("Внеси е-пошта или најави се.")
    found = auth.find_by_email(db, email)
    if found:
        return found
    first, _, last = name.strip().partition(" ")
    guest = User(first_name=first or email.split("@")[0], last_name=last, email=email.strip().lower(), phone=phone)
    db.add(guest)
    db.flush()
    return guest


def packaging_for(products, gift_wrap: bool) -> tuple[str, int]:
    """Термо-пакување (+80) ако некој производ се чува на ≤ 8 °C, и/или пакување за подарок (+100)."""
    thermal = delivery_service.needs_thermal(products)
    price = (delivery_service.THERMAL_PACKAGING_PRICE if thermal else 0) + (delivery_service.GIFT_WRAP_PRICE if gift_wrap else 0)
    return ("термо" if thermal else "стандардно"), price


def create_order(db: Session, cart: Cart, customer: User, delivery_date: date, slot: str, street: str, city: str = "Скопје",
                 gift_message: str = "", gift_wrap: bool = False, coupon_code: str = "") -> Order:
    """Креира нарачка „Креирана“ од кошничката во една трансакција. При грешка: rollback и OrderError."""
    try:
        if not cart.items:
            raise OrderError("Кошничката е празна.")
        if not delivery_service.is_bookable(db, delivery_date, slot):
            raise OrderError("Терминот за достава не е достапен. Избери друг датум или термин.")
        for item in cart.items:
            if not item.product.active or item.product.stock < item.quantity:
                raise OrderError(f"Производот {item.product.name} нема доволно на залиха.")
        subtotal = sum(i.product.price * i.quantity for i in cart.items)
        coupon = check_coupon(db, coupon_code, subtotal, customer.id)
        if coupon_code.strip() and not coupon.coupon:
            raise OrderError(coupon.message)
        packaging, packaging_price = packaging_for([i.product for i in cart.items], gift_wrap)
        order = Order(user_id=customer.id, created_at=now(), status=STATUS_CREATED,
                      total=subtotal - coupon.discount + delivery_service.DELIVERY_PRICE + packaging_price,
                      discount=coupon.discount, coupon=coupon.coupon, gift_message=gift_message, token=secrets.token_hex(8))
        for i in cart.items:
            order.items.append(OrderItem(product_id=i.product_id, quantity=i.quantity, unit_price=i.product.price, recommended=i.recommended))
        db.add(order)
        db.flush()
        db.add(Delivery(order_id=order.id, date=delivery_date, slot=slot, price=delivery_service.DELIVERY_PRICE,
                        packaging=packaging, gift_wrap=gift_wrap, packaging_price=packaging_price, street=street, city=city))
        if customer.password_hash or customer.google_id:
            exists = db.execute(select(Address).where(Address.user_id == customer.id, Address.street == street)).first()
            if not exists:
                db.add(Address(user_id=customer.id, street=street, city=city))
        db.commit()
        db.refresh(order)
        return order
    except OrderError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
