"""Заеднички зависимости и помошни функции."""
import secrets
from typing import Optional

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import Cart, User


def session_id(request: Request) -> str:
    """Генерирај или врати постоечки ID на сесијата."""
    if "sid" not in request.session:
        request.session["sid"] = secrets.token_hex(12)
    return request.session["sid"]


def get_cart(request: Request, db: Session) -> Cart:
    """Вчитај или креирај кошничка за сесијата."""
    sid = session_id(request)
    cart = db.execute(select(Cart).where(Cart.session_id == sid).options(selectinload(Cart.items))).scalars().first()
    if not cart:
        cart = Cart(session_id=sid)
        db.add(cart)
        db.commit()
    return cart


def current_user(request: Request, db: Session) -> Optional[User]:
    """Врати корисник од сесијата (најавен со лозинка или Google)."""
    uid = request.session.get("user_id")
    user = db.get(User, uid) if uid else None
    return user if user and (user.password_hash or user.google_id) else None
