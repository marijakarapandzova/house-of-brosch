"""REST API за кошничка и нарачки."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .deps import current_user, get_cart
from .models import CartItem, Order, Product, STATUS_CREATED
from .schemas import (
    CartItemRequest,
    CartItemUpdateRequest,
    CartResponse,
    CartItemResponse,
    OrderCreateRequest,
    OrderResponse,
    OrderItemResponse,
    DeliveryResponse,
    OrderListResponse,
)
from .services import orders as order_service

router = APIRouter(prefix="/api")


# ---------- КОШНИЧКА ----------


@router.get("/cart", response_model=CartResponse, tags=["Кошничка"], description="Содржина на кошничка")
def get_cart_items(request: Request, db: Session = Depends(get_db)):
    """Врати ставки во кошничка и вкупна цена."""
    cart = get_cart(request, db)
    db.refresh(cart)
    items = [
        CartItemResponse(
            product_id=i.product_id,
            name=i.product.name,
            price=i.product.price,
            quantity=i.quantity,
            recommended=i.recommended,
            line_total=i.product.price * i.quantity,
        )
        for i in cart.items
    ]
    subtotal = sum(i.line_total for i in items)
    return CartResponse(items=items, subtotal=subtotal)


@router.post("/cart/items", status_code=201, tags=["Кошничка"], description="Додавање во кошничка")
def add_to_cart(request: Request, item: CartItemRequest, db: Session = Depends(get_db)):
    """Додади производ во кошничка."""
    product = db.get(Product, item.product_id)
    if not product or not product.active:
        raise HTTPException(status_code=404, detail="Производот не е пронајден.")
    if product.stock <= 0:
        raise HTTPException(status_code=409, detail=f"Производот {product.name} нема на залиха.")

    cart = get_cart(request, db)
    existing = next((i for i in cart.items if i.product_id == item.product_id), None)

    if existing:
        if existing.quantity + item.quantity > product.stock:
            raise HTTPException(status_code=409, detail="Недоволно на залиха за оваа количина.")
        existing.quantity += item.quantity
    else:
        if item.quantity > product.stock:
            raise HTTPException(status_code=409, detail="Недоволно на залиха за оваа количина.")
        cart_item = CartItem(cart_id=cart.id, product_id=item.product_id, quantity=item.quantity)
        db.add(cart_item)

    db.commit()
    return {"status": "ok"}


@router.patch("/cart/items/{product_id}", tags=["Кошничка"], description="Ажурирање количина")
def update_cart_item(
    request: Request,
    product_id: int,
    update: CartItemUpdateRequest,
    db: Session = Depends(get_db),
):
    """Ажурирај количина на ставка. Количина 0 ја брише ставката."""
    if update.quantity < 0:
        raise HTTPException(status_code=422, detail="Количината не може да биде негативна.")

    cart = get_cart(request, db)
    item = next((i for i in cart.items if i.product_id == product_id), None)

    if not item:
        raise HTTPException(status_code=404, detail="Ставката не е во кошничка.")

    if update.quantity == 0:
        db.delete(item)
    else:
        product = db.get(Product, product_id)
        if update.quantity > product.stock:
            raise HTTPException(status_code=409, detail="Недоволно на залиха.")
        item.quantity = update.quantity

    db.commit()
    return {"status": "ok"}


@router.delete("/cart/items/{product_id}", status_code=204, tags=["Кошничка"], description="Бришење од кошничка")
def delete_from_cart(request: Request, product_id: int, db: Session = Depends(get_db)):
    """Избриши ставка од кошничка."""
    cart = get_cart(request, db)
    item = next((i for i in cart.items if i.product_id == product_id), None)

    if not item:
        raise HTTPException(status_code=404, detail="Ставката не е во кошничка.")

    db.delete(item)
    db.commit()


# ---------- НАРАЧКИ ----------


def _order_response(order: Order) -> OrderResponse:
    d = order.delivery
    return OrderResponse(
        id=order.id,
        status=order.status,
        total=order.total,
        discount=order.discount,
        items=[OrderItemResponse(product_id=i.product_id, name=i.product.name, unit_price=i.unit_price,
                                 quantity=i.quantity, recommended=i.recommended) for i in order.items],
        delivery=DeliveryResponse(date=d.date, slot=d.slot, price=d.price, street=d.street, city=d.city, packaging=d.packaging,
                                  gift_wrap=d.gift_wrap, packaging_price=d.packaging_price, tracking_no=d.tracking_no or ""),
        token=order.token,
    )


@router.post("/orders", response_model=OrderResponse, status_code=201, tags=["Нарачки"],
             description="Креира нарачка „Креирана“ од кошничката (истите правила како страницата за достава). "
                         "Најавен купувач или гостин со name и email.")
def create_order(request: Request, order_data: OrderCreateRequest, db: Session = Depends(get_db)):
    cart = get_cart(request, db)
    try:
        customer = order_service.resolve_customer(db, current_user(request, db), order_data.name or "", order_data.email or "", order_data.phone or "")
        order = order_service.create_order(
            db, cart, customer, order_data.delivery_date, order_data.slot, order_data.street, order_data.city,
            gift_message=order_data.gift_message or "", gift_wrap=order_data.gift_wrap, coupon_code=order_data.coupon_code or "")
    except order_service.OrderError as e:
        raise HTTPException(status_code=400, detail=str(e))
    request.session["order_id"] = order.id  # плаќањето продолжува на /checkout/payment
    return _order_response(order)


@router.get("/orders/{order_id}", response_model=OrderResponse, tags=["Нарачки"], description="Нарачка со статус и достава (заштитена со token, исто како /order/{id})")
def get_order(order_id: int, t: str, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if not order or not order.delivery or not t or order.token != t:
        raise HTTPException(status_code=404, detail="Нарачката не е пронајдена.")
    return _order_response(order)


@router.get("/orders", response_model=list[OrderListResponse], tags=["Нарачки"], description="Нарачките на најавениот купувач")
def get_user_orders(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Најави се за да ги видиш нарачките.")
    orders = db.execute(
        select(Order).where(Order.user_id == user.id, Order.status != STATUS_CREATED).order_by(Order.created_at.desc())
    ).scalars().all()
    return [OrderListResponse(id=o.id, status=o.status, total=o.total, created_at=o.created_at) for o in orders]
