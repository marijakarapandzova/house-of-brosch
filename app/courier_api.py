"""Мок REST API на курирската служба (за демо). Вистинскиот курир би го имал истиот договор."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .models import Delivery
from .services import delivery as delivery_service
from .services.courier import mock_tracking_no

router = APIRouter(prefix="/courier-api", tags=["courier (mock)"])


class ShipmentIn(BaseModel):
    reference: int
    date: date
    slot: str
    address: str
    thermal: bool = False


@router.get("/slots")
def slots(date: date, db: Session = Depends(get_db)):
    return {"date": date.isoformat(), "slots": delivery_service.available_slots(db, date)}


@router.post("/shipments", status_code=201)
def create_shipment(body: ShipmentIn):
    return {"tracking_no": mock_tracking_no(body.reference), "status": "закажана"}


@router.get("/shipments/{tracking_no}")
def shipment_status(tracking_no: str, db: Session = Depends(get_db)):
    d = db.execute(select(Delivery).where(Delivery.tracking_no == tracking_no)).scalars().first()
    if not d:
        raise HTTPException(404, "Непозната пратка")
    return {"tracking_no": tracking_no, "status": d.order.status, "date": d.date.isoformat(), "slot": d.slot,
            "delivered_at": d.delivered_at.isoformat() if d.delivered_at else None}
