"""Функционалности од ДЗ1 и ДЗ2 што беа додадени во ДЗ3: сметка, пакување за подарок,
препораки според историјата и купони за лојалност (дрво на одлуки). Повеќе фотографии: test_catalog_profile.py."""
from datetime import date, timedelta

from app import clock
from app.models import Coupon, Order, Product, User
from app.services import delivery, loyalty, notifications
from app.services import recommendations as rec_service
from conftest import product_id
from helpers import checkout, free_slot, order_id_from


def _paid_order(client, db, product="Тулумби", email="smetka@primer.mk", gift_wrap=False):
    client.post("/cart/add", data={"product_id": product_id(db, product)})
    assert "Пакување за подарок (+100 ден)" in client.get("/checkout/delivery").text
    d, slot = free_slot(client)
    data = {"d": d, "slot": slot, "name": "Сметка Тест", "email": email, "street": "ул. Сметка 3", "city": "Скопје"}
    if gift_wrap:
        data["gift_wrap"] = "1"
    client.post("/checkout/delivery", data=data)
    r = client.post("/checkout/pay", data={"card_number": "4242 4242 4242 4242"}, follow_redirects=False)
    return db.get(Order, order_id_from(r.headers["location"]))


# ---------- сметка (ДЗ1, подсистем 4) ----------

def test_invoice_for_paid_order(client, db):
    order = _paid_order(client, db)
    assert f"/order/{order.id}/invoice?t={order.token}" in client.get(f"/order/{order.id}?t={order.token}").text
    html = client.get(f"/order/{order.id}/invoice", params={"t": order.token}).text
    assert order.payment.invoice_no in html and "Сметка" in html and "Тулумби" in html
    assert f"{order.total:,}".replace(",", " ") + " ден" in html


def test_invoice_not_for_wrong_token_or_unpaid_order(client, db):
    order = _paid_order(client, db, email="smetka2@primer.mk")
    assert client.get(f"/order/{order.id}/invoice", params={"t": "pogresen"}).status_code == 404
    client.post("/cart/add", data={"product_id": product_id(db, "Мочи")})
    d, slot = free_slot(client)
    client.post("/checkout/delivery", data={"d": d, "slot": slot, "name": "Н", "email": "neplatena@primer.mk", "street": "ул. 1", "city": "Скопје"})
    unpaid = db.query(Order).filter(Order.status == "Креирана").order_by(Order.id.desc()).first()
    assert client.get(f"/order/{unpaid.id}/invoice", params={"t": unpaid.token}).status_code == 404


# ---------- пакување за подарок и цена со пакување (ДЗ1, подсистеми 4 и 6) ----------

def test_gift_wrap_is_added_to_the_total(client, db):
    order = _paid_order(client, db, "Тулумби", "podarok@primer.mk", gift_wrap=True)
    price = db.get(Product, product_id(db, "Тулумби")).price
    assert order.delivery.gift_wrap and order.delivery.packaging_price == delivery.GIFT_WRAP_PRICE
    assert order.total == price + delivery.DELIVERY_PRICE + delivery.GIFT_WRAP_PRICE


def test_thermal_packaging_is_added_automatically(client, db):
    cold = db.query(Product).filter(Product.storage_temp <= 8, Product.stock > 0, Product.limited.is_(False)).first()
    order = _paid_order(client, db, cold.name, "termo@primer.mk")
    assert order.delivery.packaging == "термо" and order.delivery.packaging_price == delivery.THERMAL_PACKAGING_PRICE
    assert order.total == cold.price + delivery.DELIVERY_PRICE + delivery.THERMAL_PACKAGING_PRICE


# ---------- препораки според кошничката и историјата (ДЗ1, подсистем 6) ----------

def test_logged_in_customer_gets_recommendation_from_history(client, db):
    marija = db.query(User).filter_by(email="marija.petrovska@gmail.com").one()
    cart = [product_id(db, "Мочи")]
    recs = rec_service.recommend(db, cart, user_id=marija.id)
    history = [r for r in recs if r.kind == rec_service.KIND_HISTORY]
    assert history and history[0].reason.startswith("Бидејќи претходно купи „")
    assert all(r.product.id not in cart for r in recs)
    assert not [r for r in rec_service.recommend(db, cart) if r.kind == rec_service.KIND_HISTORY]  # ненајавен


def test_history_recommendation_is_shown_in_the_cart(client, db):
    client.post("/login", data={"email": "marija.petrovska@gmail.com", "password": "marija2027"})
    client.post("/cart/add", data={"product_id": product_id(db, "Мочи")})
    assert "Бидејќи претходно купи" in client.get("/cart").text


# ---------- купони за лојалност: дрво на одлуки (ДЗ2) ----------

def _customer(db, email, kind="нов", paid=0):
    user = User(first_name="Купувач", email=email, user_type=kind)
    db.add(user)
    db.flush()
    for i in range(paid):
        db.add(Order(user_id=user.id, created_at=clock.now() - timedelta(days=10 * (i + 1)), status="Доставена", total=500))
    db.commit()
    return user


def test_migrated_customer_gets_welcome_back_coupon_once(db):
    user = _customer(db, "mig.lojal@primer.mk", "мигриран")
    coupon = loyalty.issue_coupon(db, user)
    assert coupon.kind == "добредојде назад" and coupon.value == 15 and coupon.user_id == user.id
    assert coupon.valid_until == clock.today() + timedelta(days=30)
    assert loyalty.issue_coupon(db, user) is None


def test_regular_customer_gets_10_percent_far_from_holiday(db, monkeypatch):
    user = _customer(db, "redoven@primer.mk", paid=2)
    monkeypatch.setattr(loyalty, "today", lambda: date(2027, 1, 10))  # 8 март е далеку
    coupon = loyalty.issue_coupon(db, user)
    assert coupon.kind == "лојалност" and coupon.value == 10


def test_regular_customer_gets_15_percent_before_holiday(db):
    user = _customer(db, "praznik@primer.mk", paid=2)
    assert loyalty.holiday_soon(db) is not None  # демо датум 1 март, Баклава до 8 март
    assert loyalty.issue_coupon(db, user).value == 15


def test_one_order_no_coupon_and_no_second_active_loyalty_coupon(db):
    assert loyalty.issue_coupon(db, _customer(db, "edna@primer.mk", paid=1)) is None
    user = _customer(db, "dve@primer.mk", paid=2)
    assert loyalty.issue_coupon(db, user) is not None
    assert loyalty.issue_coupon(db, user) is None
    assert db.query(Coupon).filter_by(user_id=user.id, kind="лојалност").count() == 1


def test_second_paid_order_sends_loyalty_coupon_by_email(client, db):
    email = "vtora.naracka@primer.mk"
    _paid_order(client, db, "Тулумби", email)
    assert not db.query(Coupon).join(User, Coupon.user_id == User.id).filter(User.email == email).count()
    notifications.SENT.clear()
    _paid_order(client, db, "Мадлени", email)
    coupon = db.query(Coupon).join(User, Coupon.user_id == User.id).filter(User.email == email).one()
    assert coupon.code.startswith("LOJALNOST-")
    assert any(m["to"] == email and coupon.code in m["html"] for m in notifications.SENT)
