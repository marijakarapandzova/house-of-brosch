"""NotificationService – е-пошта преку Brevo (BREVO_API_KEY). Без клуч, пораките се запишуваат во логот
и се гледаат на /admin/emails."""
import logging
from html import escape
import os
from collections import deque

import httpx

from ..clock import now

log = logging.getLogger("house_of_brosch.email")
SENT: deque = deque(maxlen=50)  # последните пораки, за админ страницата
SENDER = {"name": "House of Brosch", "email": os.getenv("BREVO_SENDER", "naracki@houseofbrosch.mk")}


def send(to_email: str, to_name: str, subject: str, html: str) -> bool:
    entry = {"to": to_email, "subject": subject, "html": html, "at": now().strftime("%d.%m %H:%M"), "via": "лог"}
    key = os.getenv("BREVO_API_KEY", "")
    ok = True
    if key:
        try:
            r = httpx.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": key, "accept": "application/json"},
                json={"sender": SENDER, "to": [{"email": to_email, "name": to_name}], "subject": subject, "htmlContent": html},
                timeout=10,
            )
            ok = r.status_code < 300
            entry["via"] = "Brevo" if ok else f"Brevo грешка {r.status_code}"
        except httpx.HTTPError as e:
            ok = False
            entry["via"] = f"Brevo грешка: {e.__class__.__name__}"
    log.info("email to=%s subject=%s via=%s", to_email, subject, entry["via"])
    SENT.appendleft(entry)
    return ok


def order_link(base_url: str, order) -> str:
    return f"{base_url}/order/{order.id}?t={order.token}"


def order_confirmed(order, base_url: str) -> None:
    d = order.delivery
    send(order.user.email, order.user.first_name, f"Нарачка {order.id} е потврдена",
         f"<p>Здраво {escape(order.user.first_name)},</p><p>Ја примивме нарачката бр. {order.id} ({order.total} ден). "
         f"Ја правиме на {order.production.date:%d.%m}, а пристигнува на {d.date:%d.%m}, {d.slot} ч.</p>"
         f"<p><a href='{order_link(base_url, order)}'>Следи ја пратката</a> · "
         f"<a href='{base_url}/order/{order.id}/invoice?t={order.token}'>Сметка</a></p>")


def status_changed(order, base_url: str) -> None:
    texts = {
        "Во транзит": "Пратката е кај курирот и пристигнува денес.",
        "Доставена": "Пратката е доставена. Како беше? Оцени ги слатките на страницата на нарачката.",
        "Одложена": "Курирот ја одложи доставата. Ќе ти јавиме нов термин.",
    }
    if order.status in texts:
        send(order.user.email, order.user.first_name, f"Нарачка {order.id}: {order.status.lower()}",
             f"<p>{texts[order.status]}</p><p><a href='{order_link(base_url, order)}'>Отвори ја нарачката</a></p>")


def issue_received(order, coupon_code: str, base_url: str) -> None:
    send(order.user.email, order.user.first_name, f"Пријава за нарачка {order.id}",
         f"<p>Ја примивме пријавата. Купон за компензација: <b>{coupon_code}</b> (−20%).</p>")


def coupon_issued(user, coupon) -> None:
    title = "Добредојде назад!" if coupon.kind == "добредојде назад" else "Благодариме што си наш редовен купувач!"
    send(user.email, user.first_name, f"Твој личен купон: −{coupon.value}%",
         f"<p>Здраво {escape(user.first_name)},</p><p>{title} Твојот купон <b>{coupon.code}</b> носи −{coupon.value}% "
         f"и важи до {coupon.valid_until:%d.%m.%Y}. Го наоѓаш и во профилот, кај „Мои купони“.</p>")
