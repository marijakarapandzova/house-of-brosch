"""House of Brosch – рути. Логиката е во app/services."""
import json
import os
import secrets
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from starlette.middleware.sessions import SessionMiddleware

from . import clock
from .api import router as api_router
from .courier_api import router as courier_router
from .database import Base, SessionLocal, engine, get_db
from .deps import current_user, get_cart, session_id
from .models import (
    STATUS_CREATED,
    STATUS_DELIVERED,
    STATUS_FLOW,
    STATUS_PROBLEM,
    Address,
    Cart,
    CartItem,
    Country,
    Coupon,
    Delivery,
    Issue,
    Order,
    OrderItem,
    Product,
    ProductPhoto,
    ProductRecommendation,
    Review,
    User,
)
from .seed import seed
from .services import orders as order_service
from .services import auth, catalog, loyalty, migration, notifications, oauth, payments, reports, reviews
from .services import delivery as delivery_service
from .services import recommendations as rec_service
from .services.courier import CourierClient
from .services.payments import OutOfStockError, SlotFullError

BASE_DIR = Path(__file__).parent
app = FastAPI(title="House of Brosch")
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY", "dev-secret-change-me"), max_age=60 * 60 * 24 * 14)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(courier_router)
app.include_router(api_router)
templates = Jinja2Templates(directory=BASE_DIR / "templates")
WORLD = json.loads((BASE_DIR / "static" / "world.json").read_text(encoding="utf-8"))
WEEKDAYS = ["пон", "вто", "сре", "чет", "пет", "саб", "нед"]
MONTHS_FULL = ["јануари", "февруари", "март", "април", "мај", "јуни", "јули", "август", "септември", "октомври", "ноември", "декември"]
templates.env.globals.update(weekdays=WEEKDAYS, months=MONTHS_FULL, flow=STATUS_FLOW, google_login=oauth.enabled,
                             gift_wrap_price=delivery_service.GIFT_WRAP_PRICE, thermal_price=delivery_service.THERMAL_PACKAGING_PRICE)
templates.env.filters["den"] = lambda v: f"{v:,}".replace(",", " ") + " ден"


def _add_missing_columns() -> None:
    """Постоечка база од постара верзија: додај ги новите колони (create_all не менува табели)."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name not in existing:
                ddl = col.type.compile(engine.dialect)
                default = ""
                if col.default is not None and not callable(col.default.arg):
                    v = col.default.arg
                    default = f" DEFAULT {'TRUE' if v is True else 'FALSE' if v is False else repr(v)}"
                with engine.begin() as conn:
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {ddl}{default}'))


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()
    with SessionLocal() as db:
        catalog.migrate_single_photos(db)
    if os.getenv("SEED", "1") == "1":
        with SessionLocal() as db:
            seed(db)


# ---------- помошни ----------

def base_url(request: Request) -> str:
    return os.getenv("PUBLIC_URL", str(request.base_url)).rstrip("/")


def declined_ids(cart: Cart) -> set[int]:
    return {int(x) for x in cart.declined.split(",") if x}


def render(request: Request, db: Session, name: str, **ctx):
    cart = get_cart(request, db)
    ctx.setdefault("cart_count", sum(i.quantity for i in cart.items))
    ctx["today"] = clock.today()
    ctx["user"] = current_user(request, db)
    ctx["flash"] = request.session.pop("flash", "")
    return templates.TemplateResponse(request, name, ctx)


def passport(user: User) -> list[Country]:
    """Пасош за десерти: земјите од кои купувачот нарачал."""
    seen = {}
    for o in user.orders:
        if o.status != STATUS_CREATED:
            for i in o.items:
                seen[i.product.country.code] = i.product.country
    return list(seen.values())


# ---------- каталог ----------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def home(request: Request, country: str = "", q: str = "", without: str = "", db: Session = Depends(get_db)):
    all_countries = db.execute(select(Country).options(selectinload(Country.products))).scalars().all()
    countries = [c for c in all_countries if any(p.active for p in c.products)]
    products = catalog.search(db, q, country, without)
    limited = db.execute(select(Product).where(Product.limited.is_(True), Product.active.is_(True), Product.available_until >= clock.today())).scalars().first()
    return render(request, db, "index.html", countries=countries, products=products, selected=country, world=WORLD, limited=limited,
                  ratings=reviews.product_ratings(db), q=q, without=without, allergens=catalog.ALLERGENS)


@app.get("/product/{product_id}", response_class=HTMLResponse)
def product_page(request: Request, product_id: int, db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if not product or not product.active:
        raise HTTPException(404, "Производот не е пронајден.")
    product_reviews = db.execute(select(Review).where(Review.product_id == product.id).order_by(Review.created_at.desc(), Review.id.desc())).scalars().all()
    goes_with = [db.get(Product, r.recommended_product_id) for r in db.execute(
        select(ProductRecommendation).where(ProductRecommendation.product_id == product.id).order_by(ProductRecommendation.score.desc())).scalars()]
    goes_with = [p for p in goes_with if p and p.active and p.stock > 0][:3]
    return render(request, db, "product.html", product=product, reviews=product_reviews, rating=reviews.product_ratings(db).get(product.id), goes_with=goes_with)


def _photo_response(photo) -> Response:
    return Response(photo.data, media_type=photo.content_type, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/product/{product_id}/photo")
def product_photo(product_id: int, db: Session = Depends(get_db)):
    """Главната фотографија на производот."""
    product = db.get(Product, product_id)
    if not product or not product.main_photo:
        raise HTTPException(404)
    return _photo_response(product.main_photo)


@app.get("/product/{product_id}/photo/{photo_id}")
def product_photo_by_id(product_id: int, photo_id: int, db: Session = Depends(get_db)):
    photo = db.get(ProductPhoto, photo_id)
    if not photo or photo.product_id != product_id:
        raise HTTPException(404)
    return _photo_response(photo)


# ---------- профил ----------

@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request, error: str = "", db: Session = Depends(get_db)):
    return render(request, db, "auth.html", mode="register", error=error)


@app.post("/register")
def register_submit(request: Request, first_name: str = Form(...), last_name: str = Form(""), email: str = Form(...),
                    phone: str = Form(""), password: str = Form(...), db: Session = Depends(get_db)):
    user, msg = auth.register(db, first_name, last_name, email, password, phone)
    if not user:
        return render(request, db, "auth.html", mode="register", error=msg, form={"first_name": first_name, "last_name": last_name, "email": email, "phone": phone})
    request.session["user_id"] = user.id
    request.session["flash"] = msg
    _give_loyalty_coupon(db, user)
    return RedirectResponse("/profile", status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/profile", db: Session = Depends(get_db)):
    return render(request, db, "auth.html", mode="login", next=next)


@app.post("/login")
def login_submit(request: Request, email: str = Form(...), password: str = Form(...), next: str = Form("/profile"), db: Session = Depends(get_db)):
    user = auth.authenticate(db, email, password)
    if not user:
        return render(request, db, "auth.html", mode="login", error="Погрешна е-пошта или лозинка.", next=next, form={"email": email})
    request.session["user_id"] = user.id
    return RedirectResponse(next if next.startswith("/") else "/profile", status_code=303)


@app.get("/login/google")
async def login_google(request: Request, next: str = "/profile"):
    if not oauth.enabled():
        raise HTTPException(404)
    request.session["login_next"] = next if next.startswith("/") else "/profile"
    return await oauth.google().authorize_redirect(request, base_url(request) + "/auth/google")


@app.get("/auth/google")
async def auth_google(request: Request, db: Session = Depends(get_db)):
    if not oauth.enabled():
        raise HTTPException(404)
    try:
        token = await oauth.google().authorize_access_token(request)
    except Exception as e:  # noqa: BLE001 – причината се запишува во логот (Render → Logs)
        import logging
        reason = getattr(e, "error", "") or e.__class__.__name__
        logging.getLogger("house_of_brosch.oauth").error("Google OAuth: %r", e)
        return render(request, db, "auth.html", mode="login",
                      error=f"Најавата преку Google не успеа ({reason}). Обиди се повторно.")
    info = token.get("userinfo") or {}
    if not info.get("email") or not info.get("email_verified", False):
        return render(request, db, "auth.html", mode="login", error="Google не врати потврдена е-пошта.")
    user, msg = auth.login_with_google(db, info["email"], info.get("given_name", ""), info.get("family_name", ""), info.get("sub", ""))
    request.session["user_id"] = user.id
    if msg:
        request.session["flash"] = msg
    _give_loyalty_coupon(db, user)
    return RedirectResponse(request.session.pop("login_next", "/profile"), status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.pop("user_id", None)
    return RedirectResponse("/", status_code=303)


@app.get("/profile", response_class=HTMLResponse)
def profile(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login?next=/profile", status_code=303)
    orders = sorted([o for o in user.orders if o.status != STATUS_CREATED], key=lambda o: o.created_at, reverse=True)
    addresses = db.execute(select(Address).where(Address.user_id == user.id)).scalars().all()
    coupons = db.execute(select(Coupon).where(Coupon.valid_until >= clock.today(), (Coupon.user_id == user.id) | (Coupon.user_id.is_(None)))).scalars().all()
    personal_kinds = {c.kind for c in coupons if c.user_id}
    # личните купони имаат предност пред општите од ист вид; „Добредојде назад“ е само за мигрираните
    coupons = [c for c in coupons if c.user_id or (c.kind not in personal_kinds and (c.kind != "добредојде назад" or user.user_type == "мигриран"))]
    return render(request, db, "profile.html", orders=orders, addresses=addresses, stamps=passport(user), coupons=coupons)


@app.post("/profile")
def profile_update(request: Request, first_name: str = Form(...), last_name: str = Form(""), phone: str = Form(""), db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    user.first_name, user.last_name, user.phone = first_name.strip(), last_name.strip(), phone.strip()
    db.commit()
    request.session["flash"] = "Податоците се зачувани."
    return RedirectResponse("/profile", status_code=303)


@app.post("/profile/password")
def profile_password(request: Request, current: str = Form(...), new: str = Form(...), db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user.password_hash and not auth.verify_password(current, user.password_hash):
        request.session["flash"] = "Тековната лозинка не е точна."
    elif len(new) < 8:
        request.session["flash"] = "Новата лозинка треба да има најмалку 8 знаци."
    else:
        user.password_hash = auth.hash_password(new)
        db.commit()
        request.session["flash"] = "Лозинката е сменета."
    return RedirectResponse("/profile", status_code=303)


@app.post("/profile/address")
def profile_address_add(request: Request, street: str = Form(...), city: str = Form("Скопје"), postal_code: str = Form("1000"), db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    db.add(Address(user_id=user.id, street=street.strip(), city=city.strip(), postal_code=postal_code.strip()))
    db.commit()
    return RedirectResponse("/profile", status_code=303)


@app.post("/profile/address/{address_id}/delete")
def profile_address_delete(request: Request, address_id: int, db: Session = Depends(get_db)):
    user = current_user(request, db)
    address = db.get(Address, address_id)
    if user and address and address.user_id == user.id:
        db.delete(address)
        db.commit()
    return RedirectResponse("/profile", status_code=303)


@app.get("/orders")
def orders_redirect():
    return RedirectResponse("/profile", status_code=303)


# ---------- кошничка и препораки ----------

@app.post("/cart/add")
def cart_add(request: Request, product_id: int = Form(...), impression_id: int = Form(0), back: str = Form("/cart"), db: Session = Depends(get_db)):
    cart = get_cart(request, db)
    product = db.get(Product, product_id)
    if not product or not product.active or product.stock <= 0:
        return RedirectResponse("/cart?msg=nema-zaliha", status_code=303)
    item = next((i for i in cart.items if i.product_id == product_id), None)
    if item:
        if item.quantity < product.stock:
            item.quantity += 1
    else:
        db.add(CartItem(cart_id=cart.id, product_id=product_id, quantity=1, recommended=bool(impression_id)))
    if impression_id:
        rec_service.mark_added(db, impression_id)
        if item:
            item.recommended = True
    db.commit()
    return RedirectResponse(back if back.startswith("/") else "/cart", status_code=303)


@app.post("/cart/update")
def cart_update(request: Request, item_id: int = Form(...), delta: int = Form(...), db: Session = Depends(get_db)):
    cart = get_cart(request, db)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item:
        item.quantity = min(item.quantity + delta, item.product.stock)
        if item.quantity <= 0:
            db.delete(item)
        db.commit()
    return RedirectResponse("/cart", status_code=303)


@app.post("/cart/decline")
def cart_decline(request: Request, product_id: int = Form(...), db: Session = Depends(get_db)):
    """Сценарио 4: одбиена препорака не се нуди повторно во оваа нарачка."""
    cart = get_cart(request, db)
    cart.declined = ",".join(str(i) for i in sorted(declined_ids(cart) | {product_id}))
    db.commit()
    return RedirectResponse("/cart", status_code=303)


@app.get("/cart", response_class=HTMLResponse)
def cart_page(request: Request, rec: int = 0, msg: str = "", db: Session = Depends(get_db)):
    cart = get_cart(request, db)
    db.refresh(cart)
    user = current_user(request, db)
    ids = [i.product_id for i in cart.items]
    recs = []
    if ids:
        recs = rec_service.recommend(db, ids, declined=declined_ids(cart), user_id=user.id if user else None)
        rec_service.log_impressions(db, cart.session_id, user.id if user else None, recs, ids)
    opened = None
    if rec:
        imp = rec_service.mark_clicked(db, rec)
        opened = next((r for r in recs if r.impression_id == rec), None) if imp else None
    subtotal = sum(i.product.price * i.quantity for i in cart.items)
    return render(request, db, "cart.html", cart=cart, recs=recs, opened=opened, subtotal=subtotal, msg=msg)


# ---------- достава ----------

@app.get("/checkout/delivery", response_class=HTMLResponse)
def delivery_page(request: Request, d: str = "", error: str = "", db: Session = Depends(get_db)):
    cart = get_cart(request, db)
    if not cart.items:
        return RedirectResponse("/cart", status_code=303)
    days = delivery_service.available_dates(db)
    chosen = date.fromisoformat(d) if d else next((x["date"] for x in days if not x["full"]), days[0]["date"])
    slots = CourierClient(db).available_slots(chosen)
    products = [i.product for i in cart.items]
    subtotal = sum(i.product.price * i.quantity for i in cart.items)
    user = current_user(request, db)
    address = db.execute(select(Address).where(Address.user_id == user.id)).scalars().first() if user else None
    thermal = delivery_service.needs_thermal(products)
    return render(request, db, "delivery.html", cart=cart, days=days, chosen=chosen, slots=slots, subtotal=subtotal,
                  thermal=thermal, thermal_price=delivery_service.THERMAL_PACKAGING_PRICE, gift_wrap_price=delivery_service.GIFT_WRAP_PRICE,
                  production=delivery_service.production_date(chosen),
                  price=delivery_service.DELIVERY_PRICE, error=error, address=address)


@app.post("/checkout/delivery")
def delivery_submit(request: Request, d: str = Form(...), slot: str = Form(...), name: str = Form(...), email: str = Form(...),
                    phone: str = Form(""), street: str = Form(...), city: str = Form("Скопје"), gift: str = Form(""),
                    gift_wrap: str = Form(""), gift_message: str = Form(""), db: Session = Depends(get_db)):
    cart = get_cart(request, db)
    if not cart.items:
        return RedirectResponse("/cart", status_code=303)
    chosen = date.fromisoformat(d)
    if not delivery_service.is_bookable(db, chosen, slot):
        return RedirectResponse(f"/checkout/delivery?d={d}&error=termin", status_code=303)
    try:
        customer = order_service.resolve_customer(db, current_user(request, db), name, email, phone)
        order = order_service.create_order(db, cart, customer, chosen, slot, street, city,
                                           gift_message=gift_message if gift else "", gift_wrap=bool(gift_wrap))
    except order_service.OrderError as e:
        request.session["flash"] = str(e)
        return RedirectResponse(f"/checkout/delivery?d={d}", status_code=303)
    request.session["order_id"] = order.id
    return RedirectResponse("/checkout/payment", status_code=303)


# ---------- плаќање ----------

def _pending_order(request: Request, db: Session) -> Optional[Order]:
    oid = request.session.get("order_id")
    order = db.get(Order, oid) if oid else None
    return order if order and order.status == STATUS_CREATED else None


def _give_loyalty_coupon(db: Session, user: Optional[User]) -> None:
    """Дрвото на одлуки за попусти (ДЗ2): нов личен купон се праќа и по е-пошта."""
    coupon = loyalty.issue_coupon(db, user)
    if coupon:
        notifications.coupon_issued(user, coupon)


def _after_paid(request: Request, db: Session, order: Order) -> RedirectResponse:
    """По успешно плаќање: пратка кај курирот, е-пошта, празна кошничка, издавање на лојален купон."""
    order.delivery.tracking_no = CourierClient(db).create_shipment(order)
    db.commit()

    notifications.order_confirmed(order, base_url(request))
    _give_loyalty_coupon(db, order.user)
    cart = get_cart(request, db)
    db.delete(cart)
    db.commit()
    request.session.pop("order_id", None)
    request.session.pop("sid", None)
    return RedirectResponse(f"/order/{order.id}?t={order.token}&new=1", status_code=303)


@app.get("/checkout/payment", response_class=HTMLResponse)
def payment_page(request: Request, error: str = "", db: Session = Depends(get_db)):
    order = _pending_order(request, db)
    if not order:
        return RedirectResponse("/cart", status_code=303)
    return render(request, db, "payment.html", order=order, error=error, coupon_msg=request.session.pop("coupon_msg", ""),
                  stamps=len(passport(order.user)), stripe=payments.stripe_enabled())


@app.post("/checkout/coupon")
def apply_coupon(request: Request, code: str = Form(""), db: Session = Depends(get_db)):
    order = _pending_order(request, db)
    if not order:
        return RedirectResponse("/cart", status_code=303)
    subtotal = sum(i.unit_price * i.quantity for i in order.items)
    result = payments.check_coupon(db, code, subtotal, order.user_id)
    if result.coupon and result.coupon.kind == "добредојде назад" and order.user.user_type != "мигриран":
        result = payments.CouponResult(None, 0, 'Купонот "Добредојде назад" е за постојните купувачи од пред веб продавницата.')
    order.coupon = result.coupon
    order.discount = result.discount
    order.total = subtotal - result.discount + order.delivery.price + order.delivery.packaging_price
    db.commit()
    request.session["coupon_msg"] = result.message
    return RedirectResponse("/checkout/payment", status_code=303)


@app.post("/checkout/pay")
def pay(request: Request, card_number: str = Form(""), db: Session = Depends(get_db)):
    order = _pending_order(request, db)
    if not order:
        return RedirectResponse("/cart", status_code=303)
    if payments.stripe_enabled():
        try:
            return RedirectResponse(payments.create_checkout_session(order, base_url(request)), status_code=303)
        except (OutOfStockError, SlotFullError) as e:
            request.session["flash"] = str(e)
            return RedirectResponse("/checkout/payment", status_code=303)
        except Exception as e:  # noqa: BLE001 – Stripe недостапен или погрешен клуч
            import logging
            logging.getLogger("house_of_brosch.stripe").error("Stripe Checkout: %s", e)
            return RedirectResponse("/checkout/payment?error=stripe", status_code=303)
    try:
        payment = payments.charge_simulated(db, order, card_number)
        if payment.status != "успешно":
            return RedirectResponse("/checkout/payment?error=odbieno", status_code=303)
        return _after_paid(request, db, order)
    except OutOfStockError as e:
        request.session["flash"] = str(e)
        return RedirectResponse("/checkout/payment", status_code=303)
    except SlotFullError as e:
        request.session["flash"] = str(e)
        return RedirectResponse("/checkout/payment", status_code=303)


@app.get("/checkout/stripe/success")
def stripe_success(request: Request, order: int, session_id: str, db: Session = Depends(get_db)):
    o = db.get(Order, order)
    if not o:
        raise HTTPException(404)
    if o.status != STATUS_CREATED:
        return RedirectResponse(f"/order/{o.id}?t={o.token}", status_code=303)
    try:
        if not payments.confirm_checkout_session(db, o, session_id):
            return RedirectResponse("/checkout/payment?error=odbieno", status_code=303)
        return _after_paid(request, db, o)
    except (OutOfStockError, SlotFullError) as e:  # парите се вратени во confirm_checkout_session
        request.session["flash"] = f"{e} Плаќањето е откажано и парите се вратени на картичката."
        return RedirectResponse("/checkout/payment", status_code=303)


# ---------- следење, пријави, оценки ----------

@app.get("/order/{order_id}", response_class=HTMLResponse)
def order_page(request: Request, order_id: int, t: str = "", new: int = 0, coupon: str = "", thanks: int = 0, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if not order or not order.delivery or order.token != t:
        raise HTTPException(404, "Нарачката не е пронајдена.")
    return render(request, db, "order.html", order=order, new=new, coupon=coupon, thanks=thanks, can_review=reviews.can_review(db, order))


@app.get("/order/{order_id}/invoice", response_class=HTMLResponse)
def order_invoice(request: Request, order_id: int, t: str = "", db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if not order or not order.delivery or order.token != t or not order.payment:
        raise HTTPException(404, "Сметката не е пронајдена.")
    return render(request, db, "invoice.html", order=order)


@app.post("/order/{order_id}/review")
async def order_review(request: Request, order_id: int, db: Session = Depends(get_db)):
    form = await request.form()
    order = db.get(Order, order_id)
    if not order or order.token != form.get("t") or not reviews.can_review(db, order):
        raise HTTPException(404)
    ratings, comments = {}, {}
    for item in order.items:
        try:
            ratings[item.product_id] = int(form.get(f"rating_{item.product_id}", 0))
        except ValueError:
            ratings[item.product_id] = 0
        comments[item.product_id] = str(form.get(f"comment_{item.product_id}", ""))
    reviews.save(db, order, ratings, comments)
    return RedirectResponse(f"/order/{order.id}?t={order.token}&thanks=1", status_code=303)


@app.post("/order/{order_id}/issue")
def report_issue(request: Request, order_id: int, t: str = Form(...), type: str = Form(...), description: str = Form(""), db: Session = Depends(get_db)):
    """Пријава за оштетена или задоцнета пратка → статус Проблематична и купон за компензација."""
    order = db.get(Order, order_id)
    if not order or order.token != t or type not in ("оштетена", "задоцнета"):
        raise HTTPException(404)
    db.add(Issue(delivery_id=order.delivery.id, type=type, description=description))
    order.status = STATUS_PROBLEM
    code = f"IZVINI{order.id}"
    if not db.execute(select(Coupon).where(Coupon.code == code)).first():
        db.add(Coupon(code=code, value=20, valid_until=clock.today() + timedelta(days=60), max_uses=1, kind="компензација", user_id=order.user_id))
    db.commit()
    notifications.issue_received(order, code, base_url(request))
    return RedirectResponse(f"/order/{order.id}?t={t}&coupon={code}", status_code=303)


# ---------- админ ----------

security = HTTPBasic()


def admin(credentials: HTTPBasicCredentials = Depends(security)) -> str:
    ok = secrets.compare_digest(credentials.username, "admin") and secrets.compare_digest(credentials.password, os.getenv("ADMIN_PASSWORD", "brosch2027"))
    if not ok:
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
    return credentials.username


@app.get("/admin", response_class=HTMLResponse)
def admin_reports(request: Request, _: str = Depends(admin), db: Session = Depends(get_db)):
    return render(request, db, "admin.html", r1=reports.upsell_monthly(db), r2=reports.recommendation_success(db),
                  r3=reports.delivery_quality_weekly(db), r4=reports.repeat_orders_monthly(db), tab="reports")


@app.get("/admin/orders", response_class=HTMLResponse)
def admin_orders(request: Request, _: str = Depends(admin), db: Session = Depends(get_db)):
    orders = db.execute(
        select(Order).join(Delivery).where(Order.status.not_in([STATUS_CREATED, STATUS_DELIVERED]), Delivery.date >= clock.today() - timedelta(days=1))
        .order_by(Delivery.date, Delivery.slot)
    ).scalars().all()
    production = {}
    for o in orders:
        if o.production:
            for i in o.items:
                production.setdefault(o.production.date, {}).setdefault(i.product.name, 0)
                production[o.production.date][i.product.name] += i.quantity
    issues = db.execute(select(Issue).order_by(Issue.status.asc(), Issue.id.desc()).limit(15)).scalars().all()
    return render(request, db, "admin_orders.html", orders=orders[:100], production=dict(sorted(production.items())[:3]), issues=issues, tab="orders")


@app.post("/admin/orders/{order_id}/next")
def admin_next_status(request: Request, order_id: int, _: str = Depends(admin), db: Session = Depends(get_db)):
    """Симулација на статусите што ги праќа курирот, според дијаграмот на состојби."""
    order = db.get(Order, order_id)
    if order and order.status in STATUS_FLOW[:-1]:
        order.status = STATUS_FLOW[STATUS_FLOW.index(order.status) + 1]
        order.delivery.status = order.status.lower()
        if order.status == STATUS_DELIVERED:
            order.delivery.delivered_at = clock.now()
        db.commit()
        notifications.status_changed(order, base_url(request))
    return RedirectResponse("/admin/orders", status_code=303)


@app.get("/admin/products", response_class=HTMLResponse)
def admin_products(request: Request, edit: int = 0, _: str = Depends(admin), db: Session = Depends(get_db)):
    products = db.execute(select(Product).order_by(Product.country_id, Product.id)).scalars().all()
    countries = db.execute(select(Country)).scalars().all()
    return render(request, db, "admin_products.html", products=products, countries=countries, editing=db.get(Product, edit) if edit else None, tab="products")


@app.post("/admin/products")
async def admin_product_save(request: Request, _: str = Depends(admin), db: Session = Depends(get_db)):
    f = await request.form()
    pid = int(f.get("product_id") or 0)
    p = db.get(Product, pid) if pid else Product()
    p.name = str(f.get("name", "")).strip()
    p.country_id = int(f.get("country_id"))
    p.price, p.stock = int(f.get("price")), int(f.get("stock"))
    p.unit, p.allergens, p.description = str(f.get("unit", "")), str(f.get("allergens", "")), str(f.get("description", ""))
    p.shelf_life_days, p.storage_temp = int(f.get("shelf_life_days") or 7), int(f.get("storage_temp") or 20)
    p.limited = bool(f.get("limited"))
    p.available_until = date.fromisoformat(str(f.get("available_until"))) if f.get("available_until") else None
    p.holiday, p.illustration = str(f.get("holiday", "")), str(f.get("illustration") or "cake")
    msg = f"Зачувано: {p.name}"
    if not pid:
        db.add(p)
        db.flush()
    # Фотографии (повеќе по производ): бришење, нова главна, нови прикачени
    for photo_id in f.getlist("delete_photo"):
        catalog.delete_photo(db, p, int(photo_id))
    if f.get("main_photo_id"):
        catalog.set_main_photo(db, p, int(f.get("main_photo_id")))
    added, errors = 0, []
    for upload in f.getlist("photos"):
        if getattr(upload, "filename", ""):
            error = catalog.add_photo(db, p, await upload.read(), upload.content_type)
            if error:
                errors.append(f"{upload.filename}: {error}")
            else:
                added += 1
    if added:
        msg += f", нови фотографии: {added}"
    if errors:
        msg += ". Не се зачувани: " + "; ".join(errors)
    db.commit()
    request.session["flash"] = msg
    return RedirectResponse(f"/admin/products?edit={p.id}#forma", status_code=303)


@app.post("/admin/products/{product_id}/delete")
def admin_product_delete(request: Request, product_id: int, _: str = Depends(admin), db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product:
        request.session["flash"] = catalog.remove(db, product)
    return RedirectResponse("/admin/products", status_code=303)


@app.post("/admin/products/{product_id}/restore")
def admin_product_restore(request: Request, product_id: int, _: str = Depends(admin), db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product:
        product.active = True
        db.commit()
        request.session["flash"] = f'"{product.name}" повторно се продава.'
    return RedirectResponse("/admin/products", status_code=303)


@app.get("/admin/countries", response_class=HTMLResponse)
def admin_countries(request: Request, edit: int = 0, _: str = Depends(admin), db: Session = Depends(get_db)):
    countries = db.execute(select(Country).order_by(Country.name)).scalars().all()
    country_product_counts = {}
    for c in countries:
        count = db.execute(select(func.count(Product.id)).where(Product.country_id == c.id)).scalar_one()
        country_product_counts[c.id] = count
    return render(request, db, "admin_countries.html", countries=countries, country_product_counts=country_product_counts,
                  editing=db.get(Country, edit) if edit else None, tab="countries")


@app.post("/admin/countries")
async def admin_country_save(request: Request, _: str = Depends(admin), db: Session = Depends(get_db)):
    f = await request.form()
    code = str(f.get("code", "")).strip().lower()

    if not code or len(code) != 2:
        request.session["flash"] = "Непознат ISO код. Користи код од 2 букви, на пр. it за Италија."
        return RedirectResponse("/admin/countries", status_code=303)

    if code not in WORLD:
        request.session["flash"] = "Непознат ISO код. Користи код од 2 букви, на пр. it за Италија."
        return RedirectResponse("/admin/countries", status_code=303)

    name = str(f.get("name", "")).strip()
    if not name:
        request.session["flash"] = "Називот е задолжителен."
        return RedirectResponse("/admin/countries", status_code=303)

    city = str(f.get("city", "")).strip()
    color = str(f.get("color", "#E4D9C5")).strip()

    country_id = int(f.get("country_id") or 0)
    country = db.get(Country, country_id) if country_id else None

    # Check for duplicate code if creating new
    if not country:
        existing = db.execute(select(Country).where(Country.code == code)).scalars().first()
        if existing:
            request.session["flash"] = "Овој код веќе постои."
            return RedirectResponse("/admin/countries", status_code=303)
        country = Country(code=code, name=name, city=city, color=color)
        db.add(country)
    else:
        # Check for duplicate code if editing to different code
        if country.code != code:
            existing = db.execute(select(Country).where(Country.code == code)).scalars().first()
            if existing:
                request.session["flash"] = "Овој код веќе постои."
                return RedirectResponse("/admin/countries", status_code=303)
        country.code = code
        country.name = name
        country.city = city
        country.color = color

    try:
        db.commit()
        request.session["flash"] = f"Зачувано: {name}"
    except Exception:
        db.rollback()
        request.session["flash"] = "Грешка при зачувување."

    return RedirectResponse("/admin/countries", status_code=303)


@app.post("/admin/countries/{country_id}/delete")
def admin_country_delete(request: Request, country_id: int, _: str = Depends(admin), db: Session = Depends(get_db)):
    country = db.get(Country, country_id)
    if country:
        product_count = db.execute(select(func.count(Product.id)).where(Product.country_id == country_id)).scalar_one()
        if product_count > 0:
            request.session["flash"] = "Земјата има производи. Префрли ги во друга земја или архивирај ги прво."
        else:
            db.delete(country)
            db.commit()
            request.session["flash"] = f"Избришана: {country.name}"
    return RedirectResponse("/admin/countries", status_code=303)


@app.post("/admin/issues/{issue_id}/resolve")
def admin_issue_resolve(issue_id: int, _: str = Depends(admin), db: Session = Depends(get_db)):
    issue = db.get(Issue, issue_id)
    if issue:
        issue.status = "решена"
        db.commit()
    return RedirectResponse("/admin/orders#prijavi", status_code=303)


@app.get("/admin/migration", response_class=HTMLResponse)
def admin_migration(request: Request, _: str = Depends(admin), db: Session = Depends(get_db)):
    return render(request, db, "admin_migration.html", result=None, tab="migration")


@app.get("/admin/migration/primer.xlsx")
def admin_migration_sample(_: str = Depends(admin)):
    from io import BytesIO
    buf = BytesIO()
    migration.sample_dataframe().to_excel(buf, index=False)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=stari_naracki_primer.xlsx"})


@app.post("/admin/migration", response_class=HTMLResponse)
async def admin_migration_run(request: Request, file: UploadFile = File(...), _: str = Depends(admin), db: Session = Depends(get_db)):
    try:
        result = migration.run(db, await file.read())
    except Exception as e:  # noqa: BLE001 – лоша датотека
        result = {"error": f"Датотеката не може да се прочита ({e.__class__.__name__}). Користи .xlsx со колоните од примерот.", "sources": []}
    return render(request, db, "admin_migration.html", result=result, filename=file.filename, tab="migration")


@app.get("/admin/emails", response_class=HTMLResponse)
def admin_emails(request: Request, _: str = Depends(admin), db: Session = Depends(get_db)):
    return render(request, db, "admin_emails.html", emails=list(notifications.SENT), brevo=bool(os.getenv("BREVO_API_KEY")), tab="emails")


@app.post("/admin/recommendations/refresh")
def admin_recommendations_refresh(request: Request, _: str = Depends(admin), db: Session = Depends(get_db)):
    from .services.recommendations import refresh_all
    count = refresh_all(db)
    request.session["flash"] = f"Препораките се пресметани за {count} производи."
    return RedirectResponse("/admin", status_code=303)