"""RecommendationService – препораки за кошничката (корисничка сторија, docs/user-stories.md).

Сличноста меѓу производите се пресметува со машинско учење: item-item косинусна сличност
(scikit-learn) врз матрицата нарачка × производ. Резултатите се чуваат во ProductRecommendation.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import (
    STATUS_CREATED,
    Order,
    OrderItem,
    Product,
    ProductRecommendation,
    RecommendationImpression,
)

MAX_RECOMMENDATIONS = 3
HOLIDAY_WINDOW_DAYS = 14

KIND_COMPLEMENTARY = "комплементарна"
KIND_HISTORY = "од историјата"
KIND_LIMITED = "лимитирано"
KIND_BESTSELLER = "најпродавано"


@dataclass
class Recommendation:
    product: Product
    kind: str
    reason: str
    source_product: Optional[Product] = None
    impression_id: Optional[int] = None


def build_similarity(db: Session) -> tuple[list[int], np.ndarray]:
    """Матрица нарачка × производ (1 = купен во таа нарачка) → косинусна сличност производ × производ."""
    rows = db.execute(select(OrderItem.order_id, OrderItem.product_id)).all()
    if not rows:
        return [], np.zeros((0, 0))
    df = pd.DataFrame(rows, columns=["order_id", "product_id"])
    matrix = (pd.crosstab(df["order_id"], df["product_id"]) > 0).astype(int)
    return matrix.columns.tolist(), cosine_similarity(matrix.T.values)


def _save_for(db: Session, product_id: int, product_ids: list[int], similarity: np.ndarray, limit: int) -> list[ProductRecommendation]:
    db.query(ProductRecommendation).filter(ProductRecommendation.product_id == product_id).delete()
    if product_id not in product_ids:
        return []
    idx = product_ids.index(product_id)
    scores = similarity[idx]
    saved = []
    for other in np.argsort(scores)[::-1]:
        if other == idx or scores[other] <= 0:
            continue
        rec = ProductRecommendation(product_id=product_id, recommended_product_id=int(product_ids[other]), score=float(scores[other]))
        db.add(rec)
        saved.append(rec)
        if len(saved) >= limit:
            break
    return saved


def refresh_saved(db: Session, product_id: int, limit: int = 5) -> list[ProductRecommendation]:
    """Ги пресметува и зачувува препораките за еден производ (сценарио 2 од корисничката сторија)."""
    product_ids, similarity = build_similarity(db)
    saved = _save_for(db, product_id, product_ids, similarity, limit)
    db.commit()
    return saved


def refresh_all(db: Session, limit: int = 5) -> int:
    """Матрицата се гради еднаш, препораките за сите производи се зачувуваат во една трансакција."""
    try:
        product_ids, similarity = build_similarity(db)
        db.query(ProductRecommendation).delete()
        for pid in product_ids:
            _save_for(db, pid, product_ids, similarity, limit)
        db.commit()
        return len(product_ids)
    except Exception:
        db.rollback()
        raise


def _is_available(product: Product, delivery_date: date) -> bool:
    if product.stock <= 0 or not product.active:
        return False
    if product.available_until and product.available_until < delivery_date:
        return False
    return True


def recommend(
    db: Session,
    cart_product_ids: list[int],
    delivery_date: Optional[date] = None,
    declined: Optional[set[int]] = None,
    user_id: Optional[int] = None,
) -> list[Recommendation]:
    """До 3 препораки: лимитирано → комплементарни од кошничката → од историјата → најпродавани."""
    declined = declined or set()
    delivery_date = delivery_date or today() + timedelta(days=2)
    in_cart = set(cart_product_ids)
    chosen: list[Recommendation] = []
    used: set[int] = set()

    def can_use(p: Optional[Product]) -> bool:
        return p is not None and p.id not in in_cart and p.id not in declined and p.id not in used and _is_available(p, delivery_date)

    # 1) Лимитирано издание за празник што доаѓа
    limited = db.execute(
        select(Product).where(Product.limited.is_(True), Product.available_until.is_not(None))
    ).scalars().all()
    for p in sorted(limited, key=lambda x: x.available_until):
        days_left = (p.available_until - today()).days
        if 0 <= days_left <= HOLIDAY_WINDOW_DAYS and can_use(p):
            reason = f"Празнично издание за {p.holiday or 'празникот'}, само до {p.available_until.day}.{p.available_until.month}, останаа {p.stock}."
            pair = db.execute(
                select(ProductRecommendation).where(ProductRecommendation.product_id.in_(cart_product_ids), ProductRecommendation.recommended_product_id == p.id)
            ).scalars().first()
            source = db.get(Product, pair.product_id) if pair else None
            if source:
                reason = f"Кој го зема „{source.name}“, најчесто го додава и ова. " + reason
            chosen.append(Recommendation(p, KIND_LIMITED, reason, source))
            used.add(p.id)
            break

    # Историјата на најавениот купувач (најновите прво); ако ја има, едно место се чува за неа
    history: list[int] = []
    if user_id:
        rows = db.execute(
            select(OrderItem.product_id).join(Order).where(Order.user_id == user_id, Order.status != STATUS_CREATED)
            .order_by(Order.created_at.desc())
        ).scalars().all()
        history = [pid for pid in dict.fromkeys(rows) if pid not in in_cart]
    cart_slots = MAX_RECOMMENDATIONS - (1 if history else 0)

    # 2) Зачувани комплементарни препораки за секој производ во кошничката
    for pid in cart_product_ids:
        if len(chosen) >= cart_slots:
            break
        saved = db.execute(
            select(ProductRecommendation).where(ProductRecommendation.product_id == pid).order_by(ProductRecommendation.score.desc())
        ).scalars().all()
        if not saved:  # Сценарио 2: нема зачувани препораки → се пресметуваат и се зачувуваат
            saved = refresh_saved(db, pid)
        source = db.get(Product, pid)
        for s_ in saved:
            p = db.get(Product, s_.recommended_product_id)
            if can_use(p):
                chosen.append(Recommendation(p, KIND_COMPLEMENTARY, f"Кој го зема „{source.name}“, најчесто го додава и ова.", source))
                used.add(p.id)
            if len(chosen) >= cart_slots:
                break

    # 3) Од историјата: производи слични (scikit-learn) на она што купувачот претходно го купил
    for pid in history:
        if len(chosen) >= MAX_RECOMMENDATIONS:
            return chosen
        bought = db.get(Product, pid)
        similar = db.execute(
            select(ProductRecommendation).where(ProductRecommendation.product_id == pid).order_by(ProductRecommendation.score.desc())
        ).scalars().all()
        for s_ in similar:
            p = db.get(Product, s_.recommended_product_id)
            if can_use(p):
                chosen.append(Recommendation(p, KIND_HISTORY, f"Бидејќи претходно купи „{bought.name}“.", bought))
                used.add(p.id)
                break

    # 4) Најпродавани како резерва
    if len(chosen) < MAX_RECOMMENDATIONS:
        best = db.execute(select(OrderItem.product_id)).scalars().all()
        for pid, _ in Counter(best).most_common():
            p = db.get(Product, pid)
            if can_use(p):
                chosen.append(Recommendation(p, KIND_BESTSELLER, "Една од најпродаваните слатки овој месец."))
                used.add(p.id)
            if len(chosen) >= MAX_RECOMMENDATIONS:
                break
    return chosen


def log_impressions(db: Session, session_id: str, user_id: Optional[int], recs: list[Recommendation], cart_product_ids: list[int]) -> None:
    """Секоја прикажана препорака се зачувува во Приказ_препорака (за извештајот Р2)."""
    for r in recs:
        existing = db.execute(
            select(RecommendationImpression).where(
                RecommendationImpression.session_id == session_id,
                RecommendationImpression.recommended_product_id == r.product.id,
                RecommendationImpression.added.is_(False),
            )
        ).scalars().first()
        if existing:
            r.impression_id = existing.id
            continue
        imp = RecommendationImpression(
            session_id=session_id,
            user_id=user_id,
            product_id=(r.source_product.id if r.source_product else cart_product_ids[0]),
            recommended_product_id=r.product.id,
            created_at=now(),
            kind=r.kind,
        )
        db.add(imp)
        db.flush()
        r.impression_id = imp.id
    db.commit()


def mark_clicked(db: Session, impression_id: int) -> Optional[RecommendationImpression]:
    imp = db.get(RecommendationImpression, impression_id)
    if imp:
        imp.clicked = True
        db.commit()
    return imp


def mark_added(db: Session, impression_id: int) -> Optional[RecommendationImpression]:
    imp = db.get(RecommendationImpression, impression_id)
    if imp:
        imp.clicked = True
        imp.added = True
        db.commit()
    return imp
