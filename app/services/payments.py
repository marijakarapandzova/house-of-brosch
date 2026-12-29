"""PaymentService - купони и плаќање преку Stripe Checkout."""
import os
import secrets
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import STATUS_CREATED, STATUS_SCHEDULED, Coupon, Order, Payment, Product, Production
from .delivery import production_date, is_bookable


class OutOfStockError(Exception):
    def __init__(self, product_name: str):
        self.product_name = product_name
        super().__init__(f"Производот {product_name} веќе не е на залиха.")


class SlotFullError(Exception):
    def __init__(self):
        super().__init__("Терминот за достава се пополни, избери друг.")


DECLINED_CARDS = {"4000000000000002"}
CURRENCY = os.getenv("STRIPE_CURRENCY", "mkd")
DENARS_PER_UNIT = {"mkd": 1.0, "eur": 61.5}


def _minor(denars: int) -> int:
    return round(denars / DENARS_PER_UNIT.get(CURRENCY, 1.0) * 100)


def stripe_enabled() -> bool:
    key = os.getenv("STRIPE_SECRET_KEY", "")
    return key.startswith("sk_") and len(key) > 20


@dataclass
class CouponResult:
    coupon: Optional[Coupon]
    discount: int
    message: str


def check_coupon(db: Session, code: str, subtotal: int, user_id: Optional[int] = None) -> CouponResult:
    code = (code or "").strip().upper()
    if not code:
        return CouponResult(None, 0, "")
    coupon = db.execute(select(Coupon).where(Coupon.code == code)).scalars().first()
    if not coupon:
        return CouponResult(None, 0, "Нема купон со тој код.")
    if coupon.valid_until < today():
        return CouponResult(None, 0, "Купонот е истечен.")
    used = db.execute(select(func.count(Order.id)).where(Order.coupon_id == coupon.id, Order.status != STATUS_CREATED)).scalar_one()
    if used >= coupon.max_uses:
        return CouponResult(None, 0, "Купонот е веќе искористен.")
    if coupon.user_id and coupon.user_id != user_id:
        return CouponResult(None, 0, "Купонот е личен и не важи за оваа сметка.")
    discount = subtotal * coupon.value // 100 if coupon.discount_type == "percent" else min(coupon.value, subtotal)
    unit = "%" if coupon.discount_type == "percent" else " ден"
    return CouponResult(coupon, discount, f"Купонот ({coupon.kind}) важи до {coupon.valid_until:%d.%m}: {coupon.value}{unit}.")


def _invoice_no(db: Session) -> str:
    count = db.execute(select(func.count(Payment.id)).where(Payment.status == "успешно")).scalar_one()
    return f"{today().year}-{count + 1:04d}"


def mark_paid(db: Session, order: Order, stripe_id: str) -> Payment:
    """Атомска трансакција: залиха, плаќање, статус „Закажана“ и изработка — сè или ништо.
    Залихата се заклучува (SELECT … FOR UPDATE на PostgreSQL) за ист производ да не се продаде двапати."""
    try:
        products_to_lock = [item.product_id for item in order.items]
        products = db.execute(
            select(Product).where(Product.id.in_(products_to_lock)).with_for_update()
        ).scalars().all()

        for item in order.items:
            product = next((p for p in products if p.id == item.product_id), None)
            if not product or product.stock < item.quantity:
                raise OutOfStockError(item.product.name)

        if not is_bookable(db, order.delivery.date, order.delivery.slot):
            raise SlotFullError()

        payment = Payment(order_id=order.id, amount=order.total, paid_at=now(), status="успешно",
                         stripe_id=stripe_id, invoice_no=_invoice_no(db))
        db.add(payment)

        order.status = STATUS_SCHEDULED
        db.add(Production(order_id=order.id, date=production_date(order.delivery.date), status="закажана"))

        for item in order.items:
            product = next((p for p in products if p.id == item.product_id))
            product.stock -= item.quantity

        db.commit()
        return payment
    except Exception:
        db.rollback()
        raise


def charge_simulated(db: Session, order: Order, card_number: str) -> Payment:
    digits = "".join(ch for ch in card_number if ch.isdigit())
    if len(digits) != 16 or digits in DECLINED_CARDS:
        payment = Payment(order_id=order.id, amount=order.total, status="одбиено", stripe_id="pi_sim_" + secrets.token_hex(6))
        db.add(payment)
        db.commit()
        return payment
    return mark_paid(db, order, "pi_sim_" + secrets.token_hex(6))


charge = charge_simulated


def create_checkout_session(order: Order, base_url: str) -> str:
    import stripe

    stripe.api_key = os.environ["STRIPE_SECRET_KEY"]
    line_items = [
        {"price_data": {"currency": CURRENCY, "unit_amount": _minor(i.unit_price),
                        "product_data": {"name": i.product.name, "description": f"{i.product.country.name}, {i.product.unit}"}},
         "quantity": i.quantity}
        for i in order.items
    ]
    line_items.append({"price_data": {"currency": CURRENCY, "unit_amount": _minor(order.delivery.price),
                                      "product_data": {"name": f"Достава {order.delivery.date:%d.%m}, {order.delivery.slot}"}}, "quantity": 1})
    if order.delivery.packaging_price > 0:
        packaging_name = "Пакување за подарок" if order.delivery.gift_wrap else "Термо-пакување"
        line_items.append({"price_data": {"currency": CURRENCY, "unit_amount": _minor(order.delivery.packaging_price),
                                          "product_data": {"name": packaging_name}}, "quantity": 1})
    params = dict(
        mode="payment",
        line_items=line_items,
        customer_email=order.user.email,
        client_reference_id=str(order.id),
        success_url=f"{base_url}/checkout/stripe/success?order={order.id}&session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{base_url}/checkout/payment?error=otkazano",
        metadata={"order_id": order.id},
    )
    if order.discount:
        coupon = stripe.Coupon.create(amount_off=_minor(order.discount), currency=CURRENCY, duration="once",
                                      name=order.coupon.code if order.coupon else "Попуст")
        params["discounts"] = [{"coupon": coupon.id}]
    session = stripe.checkout.Session.create(**params)
    return session.url


def confirm_checkout_session(db: Session, order: Order, session_id: str) -> bool:
    import stripe

    stripe.api_key = os.environ["STRIPE_SECRET_KEY"]
    session = stripe.checkout.Session.retrieve(session_id)
    if session.payment_status == "paid" and str(session.client_reference_id) == str(order.id):
        if order.status == STATUS_CREATED:
            try:
                mark_paid(db, order, session.payment_intent or session.id)
            except (OutOfStockError, SlotFullError):
                # Парите се наплатени, а залихата/терминот ги нема: враќање на парите кај Stripe
                if session.payment_intent:
                    stripe.Refund.create(payment_intent=session.payment_intent)
                raise
        return True
    return False
