"""Профили, рецензии, курир, е-пошта, Stripe, миграција и админ."""
from io import BytesIO

from app.models import Order, Review, User
from app.services import migration, notifications
from conftest import product_id
from helpers import ADMIN, checkout, free_slot, order_id_from


# ---- кориснички профили ----

def test_register_login_logout(client, db):
    r = client.post("/register", data={"first_name": "Нова", "last_name": "Купувачка", "email": "nova@primer.mk", "password": "tajna1234"}, follow_redirects=False)
    assert r.headers["location"] == "/profile"
    assert "Здраво, Нова" in client.get("/profile").text
    user = db.query(User).filter_by(email="nova@primer.mk").one()
    assert user.password_hash.startswith("$2") and "tajna1234" not in user.password_hash  # bcrypt хеш, не текст
    client.post("/logout")
    assert client.get("/profile", follow_redirects=False).status_code == 303
    assert "Погрешна" in client.post("/login", data={"email": "nova@primer.mk", "password": "pogresna1"}).text
    assert client.post("/login", data={"email": "nova@primer.mk", "password": "tajna1234"}, follow_redirects=False).headers["location"] == "/profile"


def test_migrated_customer_claims_account(client, db):
    migrated = db.query(User).filter(User.user_type == "мигриран", User.password_hash == "").first()
    r = client.post("/register", data={"first_name": migrated.first_name, "email": migrated.email, "password": "vratena123"}, follow_redirects=True)
    assert "Добредојде назад" in r.text
    # дрвото на одлуки (ДЗ2): мигриран купувач добива личен купон 15 % и е-пошта за него
    assert "DOBREDOJDE-" in r.text
    assert any(m["to"] == migrated.email and "−15%" in m["subject"] for m in notifications.SENT)


def test_short_password_rejected(client):
    assert "најмалку 8 знаци" in client.post("/register", data={"first_name": "А", "email": "a@primer.mk", "password": "123"}).text


def test_logged_in_order_appears_in_profile(client, db):
    client.post("/login", data={"email": "marija.petrovska@gmail.com", "password": "marija2027"})
    client.post("/cart/add", data={"product_id": product_id(db, "Мадлени")})
    oid = order_id_from(checkout(client, email="marija.petrovska@gmail.com").headers["location"])
    assert f"бр. {oid}" in client.get("/profile").text


# ---- рецензии ----

def test_review_only_after_delivery(client, db):
    client.post("/cart/add", data={"product_id": product_id(db, "Тулумби")})
    loc = checkout(client, email="ocena@primer.mk").headers["location"]
    oid = order_id_from(loc)
    order = db.get(Order, oid)
    assert "Како беше?" not in client.get(loc).text                     # не е доставена
    for _ in range(3):                                                  # Закажана → Подготвена → Во транзит → Доставена
        client.post(f"/admin/orders/{oid}/next", auth=ADMIN)
    page = client.get(f"/order/{oid}?t={order.token}").text
    assert "Доставена" in page and "Како беше?" in page
    pid = product_id(db, "Тулумби")
    client.post(f"/order/{oid}/review", data={"t": order.token, f"rating_{pid}": "4", f"comment_{pid}": "Одлични"})
    db.expire_all()
    assert db.query(Review).filter_by(user_id=order.user_id, product_id=pid, comment="Одлични").count() == 1
    page = client.get(f"/order/{oid}?t={order.token}").text
    assert "Како беше?" not in page                                     # само еднаш


# ---- курир и е-пошта ----

def test_courier_api_and_tracking_number(client, db):
    r = client.get("/courier-api/slots", params={"date": "2027-03-07"}).json()
    assert {s["slot"] for s in r["slots"]} == {"10–12", "14–16", "16–18"}
    client.post("/cart/add", data={"product_id": product_id(db, "Мочи")})
    oid = order_id_from(checkout(client, email="kurir@primer.mk").headers["location"])
    tracking = db.get(Order, oid).delivery.tracking_no
    assert tracking.startswith("MK")
    assert client.get(f"/courier-api/shipments/{tracking}").json()["status"] == "Закажана"


def test_emails_on_order_and_status(client, db):
    notifications.SENT.clear()
    client.post("/cart/add", data={"product_id": product_id(db, "Мочи")})
    oid = order_id_from(checkout(client, email="mejl@primer.mk").headers["location"])
    assert notifications.SENT[0]["subject"] == f"Нарачка {oid} е потврдена"
    client.post(f"/admin/orders/{oid}/next", auth=ADMIN)
    client.post(f"/admin/orders/{oid}/next", auth=ADMIN)               # Во транзит → е-пошта
    assert "во транзит" in notifications.SENT[0]["subject"]
    assert "потврдена" in client.get("/admin/emails", auth=ADMIN).text


# ---- Stripe ----

def test_stripe_checkout_redirect_and_confirmation(client, db, monkeypatch):
    from app.services import payments
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_" + "x" * 30)
    monkeypatch.setattr(payments, "create_checkout_session", lambda order, base: "https://checkout.stripe.com/c/pay/test123")
    monkeypatch.setattr(payments, "confirm_checkout_session", lambda db_, order, sid: payments.mark_paid(db_, order, "pi_test_ok") is not None)
    client.post("/cart/add", data={"product_id": product_id(db, "Алфахорес")})
    r = checkout(client, email="stripe@primer.mk")
    assert r.headers["location"].startswith("https://checkout.stripe.com/")
    oid = db.query(Order).join(User).filter(User.email == "stripe@primer.mk").one().id
    r = client.get(f"/checkout/stripe/success?order={oid}&session_id=cs_test_1", follow_redirects=False)
    assert r.headers["location"].startswith(f"/order/{oid}")
    db.expire_all()
    assert db.get(Order, oid).status == "Закажана" and db.get(Order, oid).payment.stripe_id == "pi_test_ok"


def test_welcome_coupon_only_for_migrated(client, db):
    client.post("/cart/add", data={"product_id": product_id(db, "Мадлени")})
    d, slot = free_slot(client)
    client.post("/checkout/delivery", data={"d": d, "slot": slot, "name": "Нов Нов", "email": "sosema.nov@primer.mk", "street": "ул. 2", "city": "Скопје"})
    client.post("/checkout/coupon", data={"code": "DOBREDOJDE15"})
    assert "за постојните купувачи" in client.get("/checkout/payment").text


# ---- миграција ----

def test_migration_removes_duplicates_and_reports_errors(db):
    buf = BytesIO()
    migration.sample_dataframe().to_excel(buf, index=False)
    result = migration.run(db, buf.getvalue())
    t = result["total"]
    assert t["read"] == 8 and t["duplicates"] == 1 and t["errors"] == 2 and t["imported"] == 5
    assert result["customers"] == 4                                    # Ана, Елена (по телефон), Бојан, Мила
    assert db.query(User).filter_by(email="mila.d@primer.mk", user_type="мигриран").count() == 1


def test_admin_migration_page_and_products(client):
    assert client.get("/admin/migration", auth=ADMIN).status_code == 200
    assert client.get("/admin/migration/primer.xlsx", auth=ADMIN).headers["content-type"].startswith("application/vnd.openxml")
    html = client.get("/admin/products", auth=ADMIN).text
    assert "Баклава со ф" in html


def test_google_oauth_login_links_migrated_customer(client, db, monkeypatch):
    """OAuth2 (Authlib): Google враќа потврдена е-пошта → најава; мигриран купувач ја добива својата стара сметка."""
    from app.services import oauth

    assert "Најави се со Google" not in client.get("/login").text  # без клучеви копчето го нема
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
    assert "Најави се со Google" in client.get("/login").text

    class FakeGoogle:
        async def authorize_access_token(self, request):
            return {"userinfo": {"email": "marija.petrovska@gmail.com", "email_verified": True, "given_name": "Марија"}}

    monkeypatch.setattr(oauth, "google", lambda: FakeGoogle())
    r = client.get("/auth/google", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/profile"
    assert "Марија" in client.get("/profile").text


def test_google_new_user_stays_logged_in(client, db, monkeypatch):
    """Нов корисник преку Google: google_id се зачувува, профилот е достапен."""
    from app.services import oauth

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")

    class FakeGoogle:
        async def authorize_access_token(self, request):
            return {"userinfo": {"email": "nova.kupuvacka@gmail.com", "email_verified": True, "given_name": "Нова", "sub": "1234567890"}}

    monkeypatch.setattr(oauth, "google", lambda: FakeGoogle())
    r = client.get("/auth/google", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/profile"
    profile = client.get("/profile").text
    assert "Нова" in profile
    user = db.query(User).filter_by(email="nova.kupuvacka@gmail.com").one()
    assert user.google_id == "1234567890"
    assert not user.password_hash
    r = client.post("/register", data={"first_name": "Нова", "email": "nova.kupuvacka@gmail.com", "password": "tajna1234"})
    assert "поврзана со Google" in r.text
