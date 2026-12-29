"""ORM модели – една класа по ентитет од docs/erd.mmd."""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

# Статуси од дијаграмот на промена на состојби (Домашна 2)
STATUS_CREATED = "Креирана"
STATUS_SCHEDULED = "Закажана"
STATUS_READY = "Подготвена за испорака"
STATUS_IN_TRANSIT = "Во транзит"
STATUS_DELIVERED = "Доставена"
STATUS_DELAYED = "Одложена"
STATUS_PROBLEM = "Проблематична"
STATUS_FLOW = [STATUS_CREATED, STATUS_SCHEDULED, STATUS_READY, STATUS_IN_TRANSIT, STATUS_DELIVERED]


class Country(Base):
    __tablename__ = "country"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(2), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    city: Mapped[str] = mapped_column(String(60), default="")
    color: Mapped[str] = mapped_column(String(9), default="#E4D9C5")
    products: Mapped[list["Product"]] = relationship(back_populates="country")


class Product(Base):
    __tablename__ = "product"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[int] = mapped_column(Integer)
    stock: Mapped[int] = mapped_column(Integer, default=0)
    allergens: Mapped[str] = mapped_column(String(120), default="")
    shelf_life_days: Mapped[int] = mapped_column(Integer, default=7)
    storage_temp: Mapped[int] = mapped_column(Integer, default=20)
    limited: Mapped[bool] = mapped_column(Boolean, default=False)
    available_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    holiday: Mapped[str] = mapped_column(String(40), default="")
    illustration: Mapped[str] = mapped_column(String(20), default="cake")
    unit: Mapped[str] = mapped_column(String(40), default="")
    photo: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True, deferred=True)  # фотографии (Д2)
    photo_type: Mapped[str] = mapped_column(String(30), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # архивиран производ не се продава
    country_id: Mapped[int] = mapped_column(ForeignKey("country.id"))
    country: Mapped[Country] = relationship(back_populates="products")
    # ДЗ2: „фотографии“ е повеќевредносен атрибут → посебна табела, позиција 0 е главната
    photos: Mapped[list["ProductPhoto"]] = relationship(back_populates="product", cascade="all, delete-orphan",
                                                         order_by="ProductPhoto.position")

    @property
    def main_photo(self) -> Optional["ProductPhoto"]:
        return self.photos[0] if self.photos else None

    @property
    def needs_cold(self) -> bool:
        return self.storage_temp <= 8


class User(Base):
    __tablename__ = "user_account"
    id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(60))
    last_name: Mapped[str] = mapped_column(String(60), default="")
    email: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200), default="")
    google_id: Mapped[str] = mapped_column(String(64), default="")  # OAuth2: најава преку Google
    phone: Mapped[str] = mapped_column(String(30), default="")
    user_type: Mapped[str] = mapped_column(String(20), default="нов")  # нов / мигриран
    orders: Mapped[list["Order"]] = relationship(back_populates="user")


class Address(Base):
    __tablename__ = "address"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id"))
    street: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(60), default="Скопје")
    postal_code: Mapped[str] = mapped_column(String(10), default="1000")


class Cart(Base):
    __tablename__ = "cart"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    declined: Mapped[str] = mapped_column(String(200), default="")  # одбиени препораки, „3,7“
    items: Mapped[list["CartItem"]] = relationship(back_populates="cart", cascade="all, delete-orphan")


class CartItem(Base):
    __tablename__ = "cart_item"
    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("cart.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    cart: Mapped[Cart] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


class Coupon(Base):
    __tablename__ = "coupon"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    discount_type: Mapped[str] = mapped_column(String(10), default="percent")
    value: Mapped[int] = mapped_column(Integer)
    valid_until: Mapped[date] = mapped_column(Date)
    max_uses: Mapped[int] = mapped_column(Integer, default=1000)
    kind: Mapped[str] = mapped_column(String(30), default="лојалност")  # добредојде назад / лојалност / компензација
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("user_account.id"), nullable=True)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(40), default=STATUS_CREATED)
    total: Mapped[int] = mapped_column(Integer, default=0)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(20), default="веб")
    coupon_id: Mapped[Optional[int]] = mapped_column(ForeignKey("coupon.id"), nullable=True)
    gift_message: Mapped[str] = mapped_column(String(200), default="")
    token: Mapped[str] = mapped_column(String(32), default="")
    user: Mapped[User] = relationship(back_populates="orders")
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(back_populates="order")
    delivery: Mapped[Optional["Delivery"]] = relationship(back_populates="order", uselist=False)
    production: Mapped[Optional["Production"]] = relationship(back_populates="order", uselist=False)
    coupon: Mapped[Optional[Coupon]] = relationship()

    @property
    def payment(self) -> Optional["Payment"]:
        """Успешното плаќање (за сметката); одбиените обиди остануваат во payments."""
        return next((p for p in self.payments if p.status == "успешно"), None)


class OrderItem(Base):
    __tablename__ = "order_item"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price: Mapped[int] = mapped_column(Integer)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()

    @property
    def line_total(self) -> int:
        return self.unit_price * self.quantity


class Payment(Base):
    __tablename__ = "payment"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    amount: Mapped[int] = mapped_column(Integer)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="успешно")
    stripe_id: Mapped[str] = mapped_column(String(60), default="")
    invoice_no: Mapped[str] = mapped_column(String(30), default="")
    order: Mapped[Order] = relationship(back_populates="payments")


class Delivery(Base):
    __tablename__ = "delivery"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    date: Mapped[date] = mapped_column(Date)
    slot: Mapped[str] = mapped_column(String(10))
    price: Mapped[int] = mapped_column(Integer, default=150)
    tracking_no: Mapped[str] = mapped_column(String(20), default="")
    packaging: Mapped[str] = mapped_column(String(40), default="стандардно")
    status: Mapped[str] = mapped_column(String(40), default="закажана")
    street: Mapped[str] = mapped_column(String(120), default="")
    city: Mapped[str] = mapped_column(String(60), default="Скопје")
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    gift_wrap: Mapped[bool] = mapped_column(Boolean, default=False)
    packaging_price: Mapped[int] = mapped_column(Integer, default=0)
    order: Mapped[Order] = relationship(back_populates="delivery")
    issues: Mapped[list["Issue"]] = relationship(back_populates="delivery")


class Production(Base):
    __tablename__ = "production"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), default="закажана")
    order: Mapped[Order] = relationship(back_populates="production")


class Issue(Base):
    __tablename__ = "issue"
    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("delivery.id"))
    type: Mapped[str] = mapped_column(String(20))  # оштетена / задоцнета
    status: Mapped[str] = mapped_column(String(20), default="примена")
    description: Mapped[str] = mapped_column(Text, default="")
    delivery: Mapped[Delivery] = relationship(back_populates="issues")


class Review(Base):
    __tablename__ = "review"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[date] = mapped_column(Date)


class RecommendationImpression(Base):
    """Нов ентитет од Домашна 3 (Приказ_препорака) – потребен за извештајот Р2."""
    __tablename__ = "recommendation_impression"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), default="")
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("user_account.id"), nullable=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    recommended_product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    kind: Mapped[str] = mapped_column(String(20))  # комплементарна / лимитирано / најпродавано
    clicked: Mapped[bool] = mapped_column(Boolean, default=False)
    added: Mapped[bool] = mapped_column(Boolean, default=False)
    recommended_product: Mapped[Product] = relationship(foreign_keys=[recommended_product_id])


class ProductRecommendation(Base):
    """Зачувани препораки по производ (сценарио 1 и 2 од корисничката сторија)."""
    __tablename__ = "product_recommendation"
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"), primary_key=True)
    recommended_product_id: Mapped[int] = mapped_column(ForeignKey("product.id"), primary_key=True)
    score: Mapped[float] = mapped_column(Float, default=0)


class ProductPhoto(Base):
    """Повеќе фотографии по производ, позиција 0 е главната."""
    __tablename__ = "product_photo"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    content_type: Mapped[str] = mapped_column(String(30))
    position: Mapped[int] = mapped_column(Integer, default=0)
    product: Mapped[Product] = relationship(back_populates="photos")
