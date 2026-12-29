"""Клиент за REST API на курирската служба (термини, пратки, статуси).

COURIER_API_URL покажува кон API-то на курирот. Бидејќи немаме договор со вистински курир, апликацијата
има свој мок-сервис на /courier-api (app/courier_api.py) со истиот договор. Без COURIER_API_URL
клиентот ја повикува мок-логиката директно, без мрежа (така работат и тестовите).
"""
import os
from datetime import date

import httpx
from sqlalchemy.orm import Session

from ..models import Order
from . import delivery as delivery_service


class CourierClient:
    def __init__(self, db: Session):
        self.db = db
        self.base = os.getenv("COURIER_API_URL", "").rstrip("/")

    def available_slots(self, d: date) -> list[dict]:
        if self.base:
            r = httpx.get(f"{self.base}/slots", params={"date": d.isoformat()}, timeout=8)
            r.raise_for_status()
            return r.json()["slots"]
        return delivery_service.available_slots(self.db, d)

    def create_shipment(self, order: Order) -> str:
        """Ја пријавува пратката кај курирот и го враќа бројот за следење."""
        payload = {"reference": order.id, "date": order.delivery.date.isoformat(), "slot": order.delivery.slot,
                   "address": f"{order.delivery.street}, {order.delivery.city}", "thermal": order.delivery.packaging == "термо"}
        if self.base:
            r = httpx.post(f"{self.base}/shipments", json=payload, timeout=8)
            r.raise_for_status()
            return r.json()["tracking_no"]
        return mock_tracking_no(order.id)


def mock_tracking_no(order_id: int) -> str:
    return f"MK{1000000 + order_id}"
