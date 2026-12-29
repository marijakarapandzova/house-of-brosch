import re
from datetime import date

from app.services import delivery, payments
from conftest import product_id
from helpers import free_slot


def test_production_is_scheduled_day_before_delivery():
    assert delivery.production_date(date(2027, 3, 7)) == date(2027, 3, 6)


def test_full_day_cannot_be_booked(db):
    assert not delivery.is_bookable(db, date(2027, 3, 8), "10–12")
    assert next(x for x in delivery.available_dates(db) if x["date"] == date(2027, 3, 8))["full"]


def test_full_slot_is_disabled(db):
    slots = {s["slot"]: s["full"] for s in delivery.available_slots(db, date(2027, 3, 7))}
    assert slots["16–18"] and not slots["10–12"]


def test_coupon_discount(db):
    r = payments.check_coupon(db, "kupon10", 1050)
    assert r.coupon and r.discount == 105
    assert payments.check_coupon(db, "NEMA", 1000).coupon is None


def test_declined_card_does_not_schedule_order(client, db):
    client.post("/cart/add", data={"product_id": product_id(db, "Тулумби")})
    d, slot = free_slot(client)
    client.post("/checkout/delivery", data={"d": d, "slot": slot, "name": "Ана Тест", "email": "ana@primer.mk", "street": "ул. 1", "city": "Скопје"})
    r = client.post("/checkout/pay", data={"card_number": "4000 0000 0000 0002"}, follow_redirects=False)
    assert "error=odbieno" in r.headers["location"]
    r = client.post("/checkout/pay", data={"card_number": "4242424242424242"}, follow_redirects=False)
    assert r.headers["location"].startswith("/order/")
    assert "Изработката е закажана" in client.get(r.headers["location"]).text


def test_thermal_packaging_for_cold_products(db):
    from app.models import Product
    assert delivery.needs_thermal([db.get(Product, product_id(db, "Баклава со ф'стаци"))])
    assert not delivery.needs_thermal([db.get(Product, product_id(db, "Тулумби"))])


def test_admin_reports_need_password_and_render(client):
    assert client.get("/admin").status_code == 401
    html = client.get("/admin", auth=("admin", "brosch2027")).text
    for title in ["Дополнителна продажба", "Успешност на препораките", "Квалитет на доставата", "Повторни нарачки"]:
        assert title in html
