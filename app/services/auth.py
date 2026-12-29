"""Кориснички профили: регистрација и најава. Лозинките се чуваат само како bcrypt хеш."""
from typing import Optional

import bcrypt
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import User


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    if not hashed:
        return False
    return bcrypt.checkpw(password.encode(), hashed.encode())


def find_by_email(db: Session, email: str) -> Optional[User]:
    return db.execute(select(User).where(User.email == email.strip().lower())).scalars().first()


def register(db: Session, first_name: str, last_name: str, email: str, password: str, phone: str = "") -> tuple[Optional[User], str]:
    """Нова сметка. Ако е-поштата е на мигриран купувач без лозинка, сметката се "презема" (добредојде назад)."""
    if len(password) < 8:
        return None, "Лозинката треба да има најмалку 8 знаци."
    user = find_by_email(db, email)
    if user and user.password_hash:
        return None, "Веќе постои сметка со оваа е-пошта. Најави се."
    if user and user.google_id:
        return None, 'Оваа е-пошта е поврзана со Google. Најави се со копчето "Најави се со Google".'
    if user:  # мигриран купувач или гостин од претходна нарачка
        user.password_hash = hash_password(password)
        user.first_name = first_name or user.first_name
        user.last_name = last_name or user.last_name
        user.phone = phone or user.phone
        db.commit()
        msg = "Добредојде назад! Ја поврзавме твојата сметка со претходните нарачки." if user.user_type == "мигриран" else "Сметката е креирана."
        return user, msg
    user = User(first_name=first_name, last_name=last_name, email=email.strip().lower(), phone=phone, password_hash=hash_password(password))
    db.add(user)
    db.commit()
    return user, "Сметката е креирана."


def authenticate(db: Session, email: str, password: str) -> Optional[User]:
    user = find_by_email(db, email)
    if user and verify_password(password, user.password_hash):
        return user
    return None


def login_with_google(db: Session, email: str, first_name: str = "", last_name: str = "", google_id: str = "") -> tuple[User, str]:
    """Најава преку Google: постоечка сметка (и мигриран купувач) се поврзува по е-пошта, инаку се креира нова без лозинка."""
    user = find_by_email(db, email)
    if user:
        welcome = user.user_type == "мигриран" and not user.password_hash and not user.google_id
        user.first_name = user.first_name or first_name
        user.last_name = user.last_name or last_name
        user.google_id = user.google_id or google_id or "google"
        db.commit()
        return user, "Добредојде назад! Ја поврзавме твојата сметка со претходните нарачки." if welcome else ""
    user = User(first_name=first_name or email.split("@")[0], last_name=last_name, email=email.strip().lower(), password_hash="", google_id=google_id or "google")
    db.add(user)
    db.commit()
    return user, "Сметката е креирана преку Google."
