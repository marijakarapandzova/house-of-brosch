"""Тест податоци: каталог, купувачи (нови и мигрирани), историја на нарачки за извештаите."""
import random
import secrets
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .clock import today
from .models import (
    Address,
    STATUS_DELIVERED,
    STATUS_IN_TRANSIT,
    STATUS_SCHEDULED,
    Coupon,
    Country,
    Delivery,
    Issue,
    Order,
    OrderItem,
    Payment,
    Product,
    Production,
    RecommendationImpression,
    Review,
    User,
)
from .services.delivery import DAILY_CAPACITY, SLOTS
from .services.auth import hash_password
from .services.recommendations import refresh_all

COUNTRIES = [
    ("mk", "Македонија", "Скопје", "#E1A83E"),
    ("tr", "Турција", "Истанбул", "#E9B4C2"),
    ("ar", "Аргентина", "Буенос Аирес", "#8CC7EC"),
    ("jp", "Јапонија", "Токио", "#A9C08A"),
    ("fr", "Франција", "Париз", "#C9B6E4"),
    ("pt", "Португалија", "Лисабон", "#F0C987"),
    ("in", "Индија", "Делхи", "#E8A07A"),
    ("mx", "Мексико", "Мексико Сити", "#D9A33B"),
]

# name, country, price, stock, allergens, shelf_life, temp, illustration, unit, description
PRODUCTS = [
    ("Турски локум", "tr", 450, 25, "ореви", 30, 20, "lokum", "250 g", "Со рози и ореви, посипан со шеќер во прав."),
    ("Кадаиф", "tr", 520, 12, "глутен, ореви, путер", 5, 8, "kadaif", "6 парчиња", "Хрскави конци тесто со ореви и сируп."),
    ("Тулумби", "mk", 320, 30, "глутен, јајца", 3, 20, "tulumba", "8 парчиња", "Пржено тесто натопено во сируп, какви што се продаваат во Чаршија."),
    ("Сутлијаш", "mk", 220, 18, "млеко", 3, 4, "pudding", "2 чашки", "Млечен пудинг со ориз и цимет."),
    ("Алфахорес", "ar", 380, 20, "глутен, млеко, кокос", 14, 20, "alfajor", "6 парчиња", "Меки колачи со дулсе де лече и кокос."),
    ("Мочи", "jp", 420, 15, "соја", 3, 8, "mochi", "4 парчиња", "Мека обвивка од леплив ориз со полнење од црвен грав и јагода."),
    ("Дорајаки", "jp", 360, 14, "глутен, јајца", 4, 20, "dorayaki", "4 парчиња", "Две палачинки со паста од црвен грав."),
    ("Макарони", "fr", 540, 16, "бадеми, јајца, млеко", 5, 8, "macaron", "8 парчиња", "Бадемови колачиња со ганаш од малина, пистаќ и ванила."),
    ("Мадлени", "fr", 300, 22, "глутен, јајца, путер", 7, 20, "madeleine", "8 парчиња", "Путерни колачиња во облик на школка, со лимон."),
    ("Паштел де ната", "pt", 390, 18, "глутен, јајца, млеко", 2, 8, "nata", "4 парчиња", "Крцкаво лиснато тесто и крем од жолчки, загорени одозгора."),
    ("Гулаб џамун", "in", 350, 15, "млеко, глутен", 5, 20, "jamun", "6 парчиња", "Топчиња од млечно тесто во сируп со кардамом и розова вода."),
    ("Трес лечес", "mx", 480, 10, "глутен, јајца, млеко", 3, 4, "cake", "1 парче торта", "Пандишпан натопен во три вида млеко, со облак од шлаг."),
]
LIMITED = ("Баклава со ф'стаци", "tr", 600, 10, "глутен, ф'стаци, путер", 7, 8, "baklava", "6 парчиња",
           "Четириесет кори, путер и ф'стаци, по рецепт од Газиантеп.")

# Кои производи природно одат заедно (за историјата на нарачките)
PAIRS = {
    "Турски локум": ["Баклава со ф'стаци", "Кадаиф", "Алфахорес"],
    "Тулумби": ["Алфахорес", "Сутлијаш", "Турски локум"],
    "Мочи": ["Дорајаки", "Макарони"],
    "Макарони": ["Мадлени", "Мочи"],
    "Паштел де ната": ["Мадлени", "Алфахорес"],
    "Гулаб џамун": ["Турски локум", "Тулумби"],
    "Трес лечес": ["Алфахорес", "Паштел де ната"],
    "Алфахорес": ["Тулумби", "Паштел де ната"],
}

FEMALE = ["Марија", "Ана", "Елена", "Ивана", "Сара", "Јована", "Мила", "Тамара", "Ема", "Лена", "Теа"]
MALE = ["Бојан", "Никола", "Филип", "Стефан", "Давид", "Марко", "Петар"]
SURNAMES = ["Петровск", "Николовск", "Стојановск", "Трајковск", "Илиевск", "Димовск", "Ристовск", "Спасовск"]


def _person(rng: random.Random) -> tuple[str, str]:
    if rng.random() < 0.7:
        return rng.choice(FEMALE), rng.choice(SURNAMES) + "а"
    return rng.choice(MALE), rng.choice(SURNAMES) + "и"
STREETS = ["ул. Македонија", "бул. Партизански Одреди", "ул. Орце Николов", "бул. Илинден", "ул. Водњанска", "бул. Јане Сандански"]


def seed(db: Session, n_web_orders: int = 620, rng_seed: int = 7) -> None:
    if db.execute(select(Country)).first():
        return
    rng = random.Random(rng_seed)
    t = today()

    countries = {}
    for code, name, city, color in COUNTRIES:
        c = Country(code=code, name=name, city=city, color=color)
        db.add(c)
        countries[code] = c
    db.flush()

    products = {}
    for name, cc, price, stock, allergens, life, temp, ill, unit, desc in PRODUCTS:
        p = Product(name=name, country_id=countries[cc].id, price=price, stock=stock, allergens=allergens, shelf_life_days=life,
                    storage_temp=temp, illustration=ill, unit=unit, description=desc)
        db.add(p)
        products[name] = p
    name, cc, price, stock, allergens, life, temp, ill, unit, desc = LIMITED
    holiday = date(t.year if t <= date(t.year, 3, 8) else t.year + 1, 3, 8)
    products[name] = Product(name=name, country_id=countries[cc].id, price=price, stock=stock, allergens=allergens,
                             shelf_life_days=life, storage_temp=temp, illustration=ill, unit=unit, description=desc,
                             limited=True, available_until=holiday, holiday="8 март")
    db.add(products[name])
    db.flush()

    loyalty = Coupon(code="KUPON10", value=10, valid_until=t + timedelta(days=30), kind="лојалност")
    welcome = Coupon(code="DOBREDOJDE15", value=15, valid_until=t + timedelta(days=60), kind="добредојде назад")
    db.add_all([loyalty, welcome])

    # Купувачи: мигрирани од Instagram / тетратка / Excel и нови од веб
    marija = User(first_name="Марија", last_name="Петровска", email="marija.petrovska@gmail.com", phone="070 123 456", user_type="мигриран",
                  password_hash=hash_password("marija2027"))
    db.add(marija)
    db.flush()
    db.add(Address(user_id=marija.id, street="ул. Македонија 12", city="Скопје", postal_code="1000"))

    # Личен купон за Марија (лојалност)
    marija_coupon = Coupon(code=f"LOJALNOST-{marija.id:04d}", value=10, valid_until=t + timedelta(days=30),
                           max_uses=1, kind="лојалност", user_id=marija.id)
    db.add(marija_coupon)

    migrated, new = [marija], []
    for i in range(119):
        first, last = _person(rng)
        u = User(first_name=first, last_name=last, email=f"kupuvac{i}@primer.mk", user_type="мигриран")
        db.add(u)
        migrated.append(u)
    for i in range(90):
        first, last = _person(rng)
        u = User(first_name=first, last_name=last, email=f"nov{i}@primer.mk", user_type="нов")
        db.add(u)
        new.append(u)
    db.flush()

    # Стари нарачки (пред веб продавницата) – само за историјата на мигрираните
    for u in migrated:
        for _ in range(rng.randint(1, 3)):
            when = datetime(2026, rng.randint(1, 8), rng.randint(1, 28), 12)
            p = rng.choice(list(products.values())[:-1])
            o = Order(user_id=u.id, created_at=when, status=STATUS_DELIVERED, source=rng.choice(["instagram", "тетратка", "excel"]),
                      total=p.price, token="")
            o.items.append(OrderItem(product_id=p.id, quantity=1, unit_price=p.price))
            db.add(o)

    # Веб нарачки: 5 месеци пред демо датумот
    start = t - timedelta(days=150)
    plain = [p for p in products.values() if not p.limited]
    returned = set()
    for k in range(n_web_orders):
        day = start + timedelta(days=int(150 * k / n_web_orders))
        progress = (day - start).days / 150                     # 0 → 1 низ периодот
        # мигрираните полека се враќаат (R4), нови купувачи остануваат мнозинство
        if rng.random() < 0.06 and len(returned) < 34:
            user = rng.choice([m for m in migrated[1:] if m.id not in returned])
            returned.add(user.id)
        else:
            user = rng.choice(new + [m for m in migrated if m.id in returned])
        base = rng.choice(plain)
        items = [OrderItem(product_id=base.id, quantity=rng.choice([1, 1, 2]), unit_price=base.price)]
        shown = PAIRS.get(base.name, [])
        shown_products = [products[n] for n in shown if n in products and not products[n].limited][:2]
        took_rec = rng.random() < 0.22 + 0.40 * progress            # Р1: од ~12% до ~29% од нарачките
        if took_rec and shown_products:
            rp = shown_products[0] if rng.random() < 0.7 else shown_products[-1]
            items.append(OrderItem(product_id=rp.id, quantity=1, unit_price=rp.price, recommended=True))
        elif rng.random() < 0.15:
            extra = rng.choice(plain)
            if extra.id != base.id:
                items.append(OrderItem(product_id=extra.id, quantity=1, unit_price=extra.price))
        subtotal = sum(i.unit_price * i.quantity for i in items)
        coupon = None
        if user.user_type == "мигриран" and rng.random() < 0.4:
            coupon = welcome
        elif rng.random() < 0.12:
            coupon = loyalty
        discount = subtotal * coupon.value // 100 if coupon else 0
        created = datetime.combine(day, time(rng.randint(8, 21), rng.randint(0, 59)))
        o = Order(user_id=user.id, created_at=created, status=STATUS_DELIVERED, source="веб", total=subtotal - discount + 150,
                  discount=discount, coupon=coupon, token=secrets.token_hex(8))
        o.items.extend(items)
        db.add(o)
        db.flush()
        ddate = day + timedelta(days=rng.randint(2, 5))
        slot = rng.choice(SLOTS)
        end_hour = {"10–12": 12, "14–16": 16, "16–18": 18}[slot]
        # Р3: во последната недела термините 16–18 доцнат почесто (ад хок извештај)
        late_p = 0.007 + (0.2 if slot == "16–18" and (t - ddate).days <= 9 else 0)
        late = rng.random() < late_p
        delivered = datetime.combine(ddate, time(end_hour + (1 if late else -1), rng.randint(0, 59)))
        cold = any(db.get(type(base), i.product_id).needs_cold for i in items)
        from .services.delivery import THERMAL_PACKAGING_PRICE
        packaging_price = THERMAL_PACKAGING_PRICE if cold else 0
        d = Delivery(order_id=o.id, date=ddate, slot=slot, tracking_no=f"MK{1000000 + o.id}", packaging="термо" if cold else "стандардно",
                     packaging_price=packaging_price, status="доставена", street=f"{rng.choice(STREETS)} {rng.randint(1, 120)}", delivered_at=delivered)
        db.add(d)
        db.flush()
        if rng.random() < 0.007:
            db.add(Issue(delivery_id=d.id, type="оштетена", status="решена", description="Скршена кутија."))
        if late:
            db.add(Issue(delivery_id=d.id, type="задоцнета", status="решена", description="Пристигна по терминот."))
        db.add(Payment(order_id=o.id, amount=o.total, paid_at=created, status="успешно", stripe_id=f"pi_test_{o.id}", invoice_no=f"{day.year}-{o.id:04d}"))
        db.add(Production(order_id=o.id, date=ddate - timedelta(days=1), status="готова"))
        # Р2: прикази на препораки во кошничката
        for j, sp in enumerate(shown_products):
            added = any(i.recommended and i.product_id == sp.id for i in items)
            db.add(RecommendationImpression(session_id=f"seed{o.id}", user_id=user.id, product_id=base.id, recommended_product_id=sp.id,
                                            created_at=created, kind="комплементарна", clicked=added or rng.random() < 0.25, added=added))
        if rng.random() < 0.45:
            db.add(Review(user_id=user.id, product_id=base.id, rating=rng.choices([5, 4, 3, 2], [70, 22, 6, 2])[0], created_at=ddate))

    # Нарачки за наредните денови: 8 март е полн, 7 март 16–18 е полн
    future = [(holiday, None)] * DAILY_CAPACITY + [(holiday - timedelta(days=1), "16–18")] * 5 + [(t + timedelta(days=3), None)] * 4
    for ddate, slot in future:
        user = rng.choice(new)
        p = rng.choice(plain)
        o = Order(user_id=user.id, created_at=datetime.combine(t - timedelta(days=1), time(18)), status=STATUS_SCHEDULED, source="веб",
                  total=p.price + 150, token=secrets.token_hex(8))
        o.items.append(OrderItem(product_id=p.id, quantity=1, unit_price=p.price))
        db.add(o)
        db.flush()
        db.add(Delivery(order_id=o.id, date=ddate, slot=slot or rng.choice(SLOTS), tracking_no=f"MK{1000000 + o.id}", status="закажана"))
        db.add(Production(order_id=o.id, date=ddate - timedelta(days=1)))
        db.add(Payment(order_id=o.id, amount=o.total, paid_at=o.created_at, invoice_no=f"{t.year}-{o.id:04d}"))

    # Нарачката на Марија од објектниот дијаграм, денес во транзит
    from .services.delivery import THERMAL_PACKAGING_PRICE
    o = Order(user_id=marija.id, created_at=datetime.combine(t - timedelta(days=2), time(19, 2)), status=STATUS_IN_TRANSIT, source="веб",
              total=1095 + THERMAL_PACKAGING_PRICE, discount=105, coupon=loyalty, gift_message="Среќен 8 март, мамо!", token="demo5001")
    o.items.append(OrderItem(product_id=products["Турски локум"].id, quantity=1, unit_price=450))
    o.items.append(OrderItem(product_id=products["Баклава со ф'стаци"].id, quantity=1, unit_price=600, recommended=True))
    db.add(o)
    db.flush()
    db.add(Delivery(order_id=o.id, date=t, slot="10–12", tracking_no="MK1234567", packaging="термо",
                    packaging_price=THERMAL_PACKAGING_PRICE, status="во транзит", street="ул. Македонија 12"))
    db.add(Production(order_id=o.id, date=t - timedelta(days=1), status="готова"))
    db.add(Payment(order_id=o.id, amount=o.total, paid_at=o.created_at, invoice_no=f"{t.year}-0153"))
    db.commit()

    refresh_all(db)
