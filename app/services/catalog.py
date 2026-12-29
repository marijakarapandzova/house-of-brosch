"""Каталог: пребарување, филтри, фотографии."""
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models import OrderItem, Product, ProductPhoto

ALLERGENS = ["ореви", "ф'стаци", "бадеми", "глутен", "млеко", "јајца", "соја", "кокос"]
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_PHOTO_BYTES = 2 * 1024 * 1024


def search(db: Session, q: str = "", country: str = "", without: str = "") -> list[Product]:
    """Пребарување по име, опис, земја и алергени (без разлика на големи/мали букви, и на кирилица)."""
    products = db.execute(
        select(Product).where(Product.active.is_(True)).options(selectinload(Product.country)).order_by(Product.limited.desc(), Product.id)
    ).scalars().all()
    q = (q or "").strip().lower()
    out = []
    for p in products:
        if country and p.country.code != country:
            continue
        if without and without.lower() in p.allergens.lower():
            continue
        if q and q not in f"{p.name} {p.description} {p.country.name} {p.country.city} {p.unit}".lower():
            continue
        out.append(p)
    return out


def _check_photo(data: bytes, content_type: str) -> Optional[str]:
    if content_type not in PHOTO_TYPES:
        return "Фотографијата мора да е JPG, PNG или WebP."
    if len(data) > MAX_PHOTO_BYTES:
        return "Фотографијата е поголема од 2 MB."
    return None


def _renumber(product: Product) -> None:
    for i, photo in enumerate(sorted(product.photos, key=lambda x: x.position)):
        photo.position = i


def add_photo(db: Session, product: Product, data: bytes, content_type: str) -> Optional[str]:
    """Нова фотографија на крајот; првата фотографија на производот станува главна. Враќа грешка или None."""
    error = _check_photo(data, content_type)
    if error:
        return error
    product.photos.append(ProductPhoto(data=data, content_type=content_type, position=len(product.photos)))
    db.flush()
    return None


def delete_photo(db: Session, product: Product, photo_id: int) -> None:
    photo = next((x for x in product.photos if x.id == photo_id), None)
    if photo:
        product.photos.remove(photo)
        _renumber(product)
        db.flush()


def set_main_photo(db: Session, product: Product, photo_id: int) -> None:
    photo = next((x for x in product.photos if x.id == photo_id), None)
    if photo:
        others = [x for x in sorted(product.photos, key=lambda x: x.position) if x is not photo]
        for i, x in enumerate([photo] + others):
            x.position = i
        db.flush()
        db.expire(product, ["photos"])


def migrate_single_photos(db: Session) -> None:
    """Постара верзија чуваше една фотографија во Product.photo → се префрла во ProductPhoto (позиција 0)."""
    from sqlalchemy.orm import undefer
    for product in db.execute(select(Product).where(Product.photo_type != "").options(undefer(Product.photo))).scalars():
        if product.photo and not product.photos:
            product.photos.append(ProductPhoto(data=product.photo, content_type=product.photo_type, position=0))
        product.photo, product.photo_type = None, ""
    db.commit()


def remove(db: Session, product: Product) -> str:
    """Производ што никогаш не е нарачан се брише; нарачаниот се архивира (историјата на нарачки останува)."""
    ordered = db.execute(select(OrderItem.id).where(OrderItem.product_id == product.id)).first()
    if ordered:
        product.active = False
        db.commit()
        return f"„{product.name}“ е архивиран: веќе е нарачуван, па останува во историјата, но не се продава."
    name = product.name
    from ..models import CartItem, ProductRecommendation, RecommendationImpression
    db.query(CartItem).filter(CartItem.product_id == product.id).delete()
    db.query(ProductRecommendation).filter((ProductRecommendation.product_id == product.id) | (ProductRecommendation.recommended_product_id == product.id)).delete()
    db.query(RecommendationImpression).filter((RecommendationImpression.product_id == product.id) | (RecommendationImpression.recommended_product_id == product.id)).delete()
    db.delete(product)
    db.commit()
    return f"„{name}“ е избришан."
