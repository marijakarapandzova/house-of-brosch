"""Pydantic шеми за REST API."""
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class CartItemResponse(BaseModel):
    """Ставка во кошничка."""
    product_id: int
    name: str
    price: int
    quantity: int
    recommended: bool
    line_total: int


class CartResponse(BaseModel):
    """Кошничка со ставки и вкупна цена."""
    items: list[CartItemResponse]
    subtotal: int


class CartItemRequest(BaseModel):
    """Додавање во кошничка."""
    product_id: int
    quantity: int = Field(1, ge=1)


class CartItemUpdateRequest(BaseModel):
    """Ажурирање количина."""
    quantity: int = Field(0, ge=0)


class DeliveryResponse(BaseModel):
    """Достава на нарачка."""
    date: date
    slot: str
    price: int
    street: str
    city: str
    packaging: str = "стандардно"
    gift_wrap: bool = False
    packaging_price: int = 0
    tracking_no: str = ""


class OrderItemResponse(BaseModel):
    """Ставка во нарачка."""
    product_id: int
    name: str
    unit_price: int
    quantity: int
    recommended: bool


class OrderResponse(BaseModel):
    """Нарачка со детали."""
    id: int
    status: str
    total: int
    discount: int
    items: list[OrderItemResponse]
    delivery: DeliveryResponse
    token: str


class OrderCreateRequest(BaseModel):
    """Креирање нарачка од кошничка."""
    delivery_date: date
    slot: str
    street: str
    city: str = "Скопје"
    gift_message: Optional[str] = ""
    gift_wrap: bool = False
    coupon_code: Optional[str] = ""
    name: Optional[str] = Field("", description="Само за гостин (ненајавен купувач)")
    email: Optional[str] = Field("", description="Само за гостин (ненајавен купувач)")
    phone: Optional[str] = ""


class OrderListResponse(BaseModel):
    """Нарачка во листа."""
    id: int
    status: str
    total: int
    created_at: datetime
