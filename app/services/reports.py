"""ReportService – четирите извештаи од точка 2 на Домашна 3."""
from collections import Counter, defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..clock import today
from ..models import (
    STATUS_CREATED,
    Delivery,
    Issue,
    Order,
    OrderItem,
    Product,
    RecommendationImpression,
    Review,
    User,
)
from .delivery import is_late

MONTHS = ["јан", "фев", "мар", "апр", "мај", "јун", "јул", "авг", "сеп", "окт", "ное", "дек"]


def _paid_orders(db: Session):
    return db.execute(
        select(Order).where(Order.status != STATUS_CREATED, Order.source == "веб").options(selectinload(Order.items))
    ).scalars().all()


def upsell_monthly(db: Session) -> dict:
    """Р1: % нарачки со препорачана ставка по месец + најчести парови. Цел 25%."""
    by_month: dict[tuple, list] = defaultdict(lambda: [0, 0])
    pairs: Counter = Counter()
    current = (today().year, today().month)
    for o in _paid_orders(db):
        key = (o.created_at.year, o.created_at.month)
        if key == current:  # само завршени месеци
            continue
        by_month[key][0] += 1
        rec = [i for i in o.items if i.recommended]
        if rec:
            by_month[key][1] += 1
            base = [i for i in o.items if not i.recommended]
            for r in rec:
                for b in base:
                    pairs[(b.product_id, r.product_id)] += 1
    rows = []
    for (y, m) in sorted(by_month):
        total, with_rec = by_month[(y, m)]
        rows.append({"label": f"{MONTHS[m - 1]} {str(y)[2:]}", "total": total, "with_rec": with_rec, "pct": round(100 * with_rec / total, 1) if total else 0})
    top = []
    for (a, b), n in pairs.most_common(5):
        top.append({"from": db.get(Product, a).name, "to": db.get(Product, b).name, "count": n})
    return {"rows": rows, "top": top, "target": 25}


def recommendation_success(db: Session) -> dict:
    """Р2 (ад хок): прикажани → кликнати → додадени → купени, по вид и по производ."""
    imps = db.execute(select(RecommendationImpression)).scalars().all()
    bought = Counter(
        db.execute(select(OrderItem.product_id).join(Order).where(OrderItem.recommended.is_(True), Order.status != STATUS_CREATED)).scalars().all()
    )
    by_kind = defaultdict(lambda: {"shown": 0, "clicked": 0, "added": 0})
    by_product = defaultdict(lambda: {"shown": 0, "added": 0})
    for i in imps:
        k = by_kind[i.kind]
        k["shown"] += 1
        k["clicked"] += int(i.clicked)
        k["added"] += int(i.added)
        p = by_product[i.recommended_product_id]
        p["shown"] += 1
        p["added"] += int(i.added)
    kinds = [{"kind": kind, **v, "conv": round(100 * v["added"] / v["shown"], 1) if v["shown"] else 0} for kind, v in by_kind.items()]
    products = []
    for pid, v in by_product.items():
        if v["shown"] >= 5:
            products.append({"name": db.get(Product, pid).name, **v, "bought": bought.get(pid, 0), "conv": round(100 * v["added"] / v["shown"], 1)})
    products.sort(key=lambda r: r["conv"], reverse=True)
    totals = {k: sum(v[k] for v in by_kind.values()) for k in ("shown", "clicked", "added")}
    totals["bought"] = sum(bought.values())
    return {"kinds": sorted(kinds, key=lambda r: -r["shown"]), "best": products[:3], "worst": products[-3:][::-1], "totals": totals}


def delivery_quality_weekly(db: Session, weeks: int = 8) -> dict:
    """Р3: % оштетени и задоцнети по недела, со граница 3%; просечна оценка (цел > 4.5)."""
    end = today()
    start = end - timedelta(weeks=weeks)
    deliveries = db.execute(
        select(Delivery).where(Delivery.delivered_at.is_not(None), Delivery.date >= start, Delivery.date < end).options(selectinload(Delivery.issues))
    ).scalars().all()
    buckets = defaultdict(lambda: {"total": 0, "damaged": 0, "late": 0})
    by_slot = defaultdict(lambda: {"total": 0, "damaged": 0, "late": 0})
    for d in deliveries:
        monday = d.date - timedelta(days=d.date.weekday())
        damaged = any(i.type == "оштетена" for i in d.issues)
        late = is_late(d)
        for b in (buckets[monday], by_slot[d.slot]):
            b["total"] += 1
            b["damaged"] += int(damaged)
            b["late"] += int(late)
    rows = []
    for monday in sorted(buckets):
        b = buckets[monday]
        rows.append({"label": f"{monday.day}.{monday.month}", **b,
                     "damaged_pct": round(100 * b["damaged"] / b["total"], 1), "late_pct": round(100 * b["late"] / b["total"], 1),
                     "problem_pct": round(100 * (b["damaged"] + b["late"]) / b["total"], 1)})
    ratings = db.execute(select(Review.rating)).scalars().all()
    slots = [{"slot": s, **v, "pct": round(100 * (v["damaged"] + v["late"]) / v["total"], 1) if v["total"] else 0} for s, v in sorted(by_slot.items())]
    alert = bool(rows) and rows[-1]["problem_pct"] > 3
    return {"rows": rows, "slots": slots, "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None, "limit": 3, "alert": alert}


def repeat_orders_monthly(db: Session) -> dict:
    """Р4: кумулативен % мигрирани купувачи со нова (веб) нарачка. Цел 30% во првата година."""
    migrated = db.execute(select(User).where(User.user_type == "мигриран")).scalars().all()
    total = len(migrated) or 1
    first_web: dict[int, date] = {}
    for o in _paid_orders(db):
        if o.user.user_type == "мигриран":
            d = o.created_at.date()
            if o.user_id not in first_web or d < first_web[o.user_id]:
                first_web[o.user_id] = d
    months = sorted({(d.year, d.month) for d in first_web.values()})
    rows, running = [], 0
    for (y, m) in months:
        running += sum(1 for d in first_web.values() if (d.year, d.month) == (y, m))
        rows.append({"label": f"{MONTHS[m - 1]} {str(y)[2:]}", "count": running, "pct": round(100 * running / total, 1)})
    coupons = Counter()
    for o in _paid_orders(db):
        if o.coupon:
            coupons[o.coupon.kind] += 1
    return {"rows": rows, "migrated": len(migrated), "returned": len(first_web), "target": 30,
            "coupons": [{"kind": k, "count": v} for k, v in coupons.most_common()]}
