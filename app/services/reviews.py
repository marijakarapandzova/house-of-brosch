"""Рецензии: оценка по доставата."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import today
from ..models import STATUS_DELIVERED, Order, Review


def is_reviewed(db: Session, order: Order) -> bool:
    ids = [i.product_id for i in order.items]
    q = select(func.count(Review.id)).where(Review.user_id == order.user_id, Review.product_id.in_(ids), Review.created_at >= order.created_at.date())
    return db.execute(q).scalar_one() > 0


def can_review(db: Session, order: Order) -> bool:
    return order.status == STATUS_DELIVERED and not is_reviewed(db, order)


def save(db: Session, order: Order, ratings: dict[int, int], comments: dict[int, str]) -> int:
    saved = 0
    for item in order.items:
        rating = ratings.get(item.product_id)
        if rating and 1 <= rating <= 5:
            db.add(Review(user_id=order.user_id, product_id=item.product_id, rating=rating,
                          comment=(comments.get(item.product_id) or "")[:500], created_at=today()))
            saved += 1
    db.commit()
    return saved


def product_ratings(db: Session) -> dict[int, tuple[float, int]]:
    rows = db.execute(select(Review.product_id, func.avg(Review.rating), func.count(Review.id)).group_by(Review.product_id)).all()
    return {pid: (round(float(avg), 1), n) for pid, avg, n in rows}
