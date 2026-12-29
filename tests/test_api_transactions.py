"""REST API за кошничка и нарачки (/api/...) и атомската трансакција при плаќање."""
from datetime import timedelta

import pytest

from app import clock
from app.models import Order, Payment, Product, Production
from app.services import delivery, payments
from app.services.payments import OutOfStockError, SlotFullError
from conftest import product_id

GUEST = {"name": "Гостин Тест", "email": "api.gostin@primer.mk"}


def free_date_slot(db):
    """Прв слободен датум и термин според правилата на DeliveryService."""
    for day in delivery.available_dates(db):
        if day["full"]:
            continue
        for s in delivery.available_slots(db, day["date"]):
            if not s["full"]:
                return day["date"], s["slot"]
    raise AssertionError("нема слободен термин")


def order_body(db, **extra):
    d, slot = free_date_slot(db)
    return {"delivery_date": d.isoformat(), "slot": slot, "street": "ул. API 1", "city": "Скопје", **GUEST, **extra}


def api_order(client, db, product="Кадаиф", qty=1, **extra):
    assert client.post("/api/cart/items", json={"product_id": product_id(db, product), "quantity": qty}).status_code == 201
    return client.post("/api/orders", json=order_body(db, **extra))


# ---------- кошничка ----------

def test_cart_add_patch_delete_get(client, db):
    assert client.get("/api/cart").json() == {"items": [], "subtotal": 0}
    pid = product_id(db, "Мадлени")
    assert client.post("/api/cart/items", json={"product_id": pid, "quantity": 2}).status_code == 201
    cart = client.get("/api/cart").json()
    assert cart["items"][0]["quantity"] == 2 and cart["subtotal"] == 600
    assert client.patch(f"/api/cart/items/{pid}", json={"quantity": 3}).status_code == 200
    assert client.get("/api/cart").json()["subtotal"] == 900
    assert client.delete(f"/api/cart/items/{pid}").status_code == 204
    assert client.get("/api/cart").json()["items"] == []


def test_cart_patch_zero_removes_and_negative_is_rejected(client, db):
    pid = product_id(db, "Тулумби")
    client.post("/api/cart/items", json={"product_id": pid, "quantity": 1})
    assert client.patch(f"/api/cart/items/{pid}", json={"quantity": -1}).status_code == 422
    client.patch(f"/api/cart/items/{pid}", json={"quantity": 0})
    assert client.get("/api/cart").json()["items"] == []


def test_cart_unknown_product_404_and_no_stock_409(client, db):
    assert client.post("/api/cart/items", json={"product_id": 9999}).status_code == 404
    p = db.get(Product, product_id(db, "Мочи"))
    p.stock = 0
    db.commit()
    r = client.post("/api/cart/items", json={"product_id": p.id})
    assert r.status_code == 409 and "залиха" in r.json()["detail"]


def test_api_and_html_share_the_same_cart(client, db):
    client.post("/api/cart/items", json={"product_id": product_id(db, "Дорајаки")})
    assert "Дорајаки" in client.get("/cart").text


# ---------- нарачки ----------

def test_create_order_and_read_it_with_token(client, db):
    r = api_order(client, db, "Кадаиф", gift_wrap=True)
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["status"] == "Креирана" and len(o["items"]) == 1
    kadaif = db.get(Product, product_id(db, "Кадаиф"))
    packaging = delivery.GIFT_WRAP_PRICE + (delivery.THERMAL_PACKAGING_PRICE if kadaif.needs_cold else 0)
    assert o["delivery"]["gift_wrap"] is True and o["delivery"]["packaging_price"] == packaging
    assert o["total"] == kadaif.price + delivery.DELIVERY_PRICE + packaging
    got = client.get(f"/api/orders/{o['id']}", params={"t": o["token"]})
    assert got.status_code == 200 and got.json()["id"] == o["id"]
    assert client.get(f"/api/orders/{o['id']}", params={"t": "pogresen"}).status_code == 404


def test_create_order_errors(client, db):
    r = client.post("/api/orders", json=order_body(db))
    assert r.status_code == 400 and "празна" in r.json()["detail"]
    client.post("/api/cart/items", json={"product_id": product_id(db, "Турски локум")})
    too_early = order_body(db, delivery_date=clock.today().isoformat())
    r = client.post("/api/orders", json=too_early)
    assert r.status_code == 400 and "достапен" in r.json()["detail"]
    r = client.post("/api/orders", json=order_body(db, coupon_code="NEPOSTOI"))
    assert r.status_code == 400 and "купон" in r.json()["detail"]
    r = client.post("/api/orders", json=order_body(db, name="", email=""))
    assert r.status_code == 400 and "е-пошта" in r.json()["detail"]


def test_orders_list_requires_login_and_shows_paid_orders(client, db):
    assert client.get("/api/orders").status_code == 401
    client.post("/login", data={"email": "marija.petrovska@gmail.com", "password": "marija2027"})
    r = api_order(client, db, "Мадлени", name="", email="")
    assert r.status_code == 201
    client.post("/checkout/pay", data={"card_number": "4242 4242 4242 4242"})
    ids = [o["id"] for o in client.get("/api/orders").json()]
    assert r.json()["id"] in ids


# ---------- атомска трансакција при плаќање ----------

def _created_order(client, db, product, qty=1):
    r = api_order(client, db, product, qty)
    assert r.status_code == 201, r.text
    return db.get(Order, r.json()["id"])


def test_last_piece_cannot_be_sold_twice(client, db):
    p = db.get(Product, product_id(db, "Паштел де ната"))
    p.stock = 1
    db.commit()
    first = _created_order(client, db, "Паштел де ната")
    r = client.post("/api/orders", json=order_body(db))  # истата кошничка, втора нарачка пред првата да е платена
    assert r.status_code == 201, r.text
    second = db.get(Order, r.json()["id"])
    payments.mark_paid(db, first, "pi_test_1")
    db.refresh(p)
    assert p.stock == 0
    with pytest.raises(OutOfStockError):
        payments.mark_paid(db, second, "pi_test_2")
    db.expire_all()
    assert db.get(Order, second.id).status == "Креирана"
    assert db.query(Payment).filter_by(order_id=second.id).count() == 0
    assert db.query(Production).filter_by(order_id=second.id).count() == 0
    assert db.get(Product, p.id).stock == 0


def test_full_slot_at_payment_time_is_rolled_back(client, db, monkeypatch):
    order = _created_order(client, db, "Кадаиф")
    stock_before = db.get(Product, product_id(db, "Кадаиф")).stock
    monkeypatch.setattr(payments, "is_bookable", lambda *a: False)
    with pytest.raises(SlotFullError):
        payments.mark_paid(db, order, "pi_test_3")
    db.expire_all()
    assert db.get(Order, order.id).status == "Креирана"
    assert db.get(Product, product_id(db, "Кадаиф")).stock == stock_before


def test_error_in_the_middle_rolls_everything_back(client, db, monkeypatch):
    order = _created_order(client, db, "Кадаиф", qty=2)
    stock_before = db.get(Product, product_id(db, "Кадаиф")).stock

    def boom(_):
        raise RuntimeError("симулирана грешка")

    monkeypatch.setattr(payments, "production_date", boom)
    with pytest.raises(RuntimeError):
        payments.mark_paid(db, order, "pi_test_4")
    db.expire_all()
    assert db.get(Order, order.id).status == "Креирана"
    assert db.query(Payment).filter_by(order_id=order.id).count() == 0
    assert db.query(Production).filter_by(order_id=order.id).count() == 0
    assert db.get(Product, product_id(db, "Кадаиф")).stock == stock_before


def test_out_of_stock_on_html_payment_shows_message(client, db):
    p = db.get(Product, product_id(db, "Мочи"))
    _created_order(client, db, "Мочи")
    p.stock = 0
    db.commit()
    r = client.post("/checkout/pay", data={"card_number": "4242 4242 4242 4242"})
    assert "веќе не е на залиха" in r.text
