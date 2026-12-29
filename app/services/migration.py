"""Миграција на постоечките купувачи и нарачки (Instagram пораки, тетратка, Excel) со Pandas.

Очекувани колони во Excel: izvor, ime, prezime, email, telefon, proizvod, datum, iznos.
Дупликатите се препознаваат по е-пошта, а ако ја нема, по телефон.
"""
from datetime import datetime
from io import BytesIO

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import STATUS_DELIVERED, Order, OrderItem, Product, User

REQUIRED = ["izvor", "ime", "email", "telefon", "proizvod", "datum", "iznos"]


def _clean_phone(v) -> str:
    digits = "".join(ch for ch in str(v or "") if ch.isdigit())
    if digits.startswith("389"):
        digits = "0" + digits[3:]
    return digits


def run(db: Session, data: bytes | str) -> dict:
    df = pd.read_excel(BytesIO(data) if isinstance(data, bytes) else data, dtype=str).fillna("")
    df.columns = [c.strip().lower() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        return {"error": f"Недостасуваат колони: {', '.join(missing)}", "sources": []}

    df["email"] = df["email"].str.strip().str.lower()
    df["telefon"] = df["telefon"].map(_clean_phone)
    df["key"] = df["email"].where(df["email"] != "", df["telefon"])
    products = {p.name.lower(): p for p in db.execute(select(Product)).scalars()}

    report: dict[str, dict] = {}
    seen_rows: set = set()
    users_by_key: dict[str, User] = {}
    for _, row in df.iterrows():
        src = row["izvor"].strip().lower() or "непознат"
        r = report.setdefault(src, {"source": src, "read": 0, "imported": 0, "duplicates": 0, "errors": 0, "error_rows": []})
        r["read"] += 1
        key = row["key"]
        product = products.get(row["proizvod"].strip().lower())
        try:
            when = pd.to_datetime(row["datum"], dayfirst=True).to_pydatetime()
            amount = int(float(row["iznos"]))
        except (ValueError, TypeError):
            when, amount = None, 0
        if not key or not product or when is None:
            r["errors"] += 1
            r["error_rows"].append(f"{row['ime']} {row.get('prezime', '')}: " + ("нема е-пошта и телефон" if not key else "непознат производ" if not product else "лош датум"))
            continue
        row_id = (key, product.id, when.date())
        if row_id in seen_rows:  # истата нарачка во два извора
            r["duplicates"] += 1
            continue
        seen_rows.add(row_id)
        user = users_by_key.get(key)
        if not user:
            q = select(User).where(User.email == key) if "@" in key else select(User).where(User.phone == key)
            user = db.execute(q).scalars().first()
        if not user:
            email = key if "@" in key else f"tel{key}@migracija.local"
            user = User(first_name=row["ime"].strip() or "Купувач", last_name=row.get("prezime", "").strip(), email=email,
                        phone=row["telefon"], user_type="мигриран")
            db.add(user)
            db.flush()
        users_by_key[key] = user
        order = Order(user_id=user.id, created_at=datetime.combine(when.date(), datetime.min.time()), status=STATUS_DELIVERED,
                      source=src, total=amount, token="")
        order.items.append(OrderItem(product_id=product.id, quantity=1, unit_price=amount))
        db.add(order)
        r["imported"] += 1
    db.commit()
    sources = list(report.values())
    total = {k: sum(s[k] for s in sources) for k in ("read", "imported", "duplicates", "errors")}
    return {"sources": sources, "total": total, "customers": len(users_by_key)}


def sample_dataframe() -> pd.DataFrame:
    """Пример податоци од старите извори, со намерни дупликати и грешки."""
    rows = [
        ("instagram", "Ана", "Николовска", "ana.n@primer.mk", "070 111 222", "Тулумби", "12.03.2026", "320"),
        ("instagram", "Елена", "Трајковска", "", "+389 71 333 444", "Турски локум", "02.04.2026", "450"),
        ("tetratka", "Ана", "Николовска", "ana.n@primer.mk", "070111222", "Тулумби", "12.03.2026", "320"),
        ("tetratka", "Бојан", "Ристовски", "bojan.r@primer.mk", "075 555 666", "Алфахорес", "20.05.2026", "380"),
        ("excel", "Мила", "Димовска", "mila.d@primer.mk", "078 777 888", "Макарони", "01.06.2026", "540"),
        ("excel", "Мила", "Димовска", "MILA.D@primer.mk", "078777888", "Мочи", "15.07.2026", "420"),
        ("excel", "Тамара", "Илиевска", "", "", "Мадлени", "03.08.2026", "300"),
        ("instagram", "Сара", "Спасовска", "sara.s@primer.mk", "070 999 000", "Колач што не постои", "09.08.2026", "250"),
    ]
    return pd.DataFrame(rows, columns=["izvor", "ime", "prezime", "email", "telefon", "proizvod", "datum", "iznos"])
