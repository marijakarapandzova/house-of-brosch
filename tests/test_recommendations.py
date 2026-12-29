"""Тестови за корисничката сторија за препораката (docs/user-stories.md)."""
import re

from app.models import OrderItem, ProductRecommendation, RecommendationImpression
from conftest import product_id
from helpers import free_slot


def _rec_ids(html: str) -> list[int]:
    return [int(x) for x in re.findall(r"/cart\?rec=(\d+)", html)]


def test_scenario_1_saved_recommendations_are_shown_and_logged(client, db):
    # Ако: за локумот веќе има зачувано препораки и купувачот го има во кошничката
    lokum = product_id(db, "Турски локум")
    assert db.query(ProductRecommendation).filter_by(product_id=lokum).count() > 0
    client.post("/cart/add", data={"product_id": lokum}, follow_redirects=False)
    before = db.query(RecommendationImpression).count()
    # Кога: ја отвора кошничката
    html = client.get("/cart").text
    # Тогаш: до три препораки со причина, и секоја е зачувана во Приказ_препорака
    ids = _rec_ids(html)
    assert 1 <= len(ids) <= 3
    assert "најчесто го додава" in html or "Празнично издание" in html
    db.expire_all()
    assert db.query(RecommendationImpression).count() == before + len(ids)


def test_scenario_2_no_saved_recommendations_are_computed_and_saved(client, db):
    # Ако: за мочито нема зачувано препораки, купувачот е нов (без историја)
    mochi = product_id(db, "Мочи")
    db.query(ProductRecommendation).filter_by(product_id=mochi).delete()
    db.commit()
    client.post("/cart/add", data={"product_id": mochi})
    # Кога: ја отвора кошничката
    html = client.get("/cart").text
    # Тогаш: препораките се пресметани од нарачките на другите, зачувани и прикажани
    db.expire_all()
    assert db.query(ProductRecommendation).filter_by(product_id=mochi).count() > 0
    assert len(_rec_ids(html)) >= 1


def test_scenario_3_accepting_adds_item_and_marks_it_recommended(client, db):
    lokum = product_id(db, "Турски локум")
    client.post("/cart/add", data={"product_id": lokum})
    imp_id = _rec_ids(client.get("/cart").text)[0]
    imp = db.get(RecommendationImpression, imp_id)
    rec_product = imp.recommended_product_id
    # купувачот ја отвора препораката (клик) и избира „Додај во кошничка“
    assert "Додај во кошничка" in client.get(f"/cart?rec={imp_id}").text
    client.post("/cart/add", data={"product_id": rec_product, "impression_id": imp_id})
    html = client.get("/cart").text
    db.expire_all()
    imp = db.get(RecommendationImpression, imp_id)
    assert imp.clicked and imp.added
    assert "препорака" in html
    # и при плаќање ставката е означена како препорачана во Ставка_нарачка
    d, slot = free_slot(client)
    client.post("/checkout/delivery", data={"d": d, "slot": slot, "name": "Тест Купувач", "email": "test3@primer.mk", "street": "ул. Тест 1", "city": "Скопје"})
    r = client.post("/checkout/pay", data={"card_number": "4242 4242 4242 4242"}, follow_redirects=False)
    order_id = int(re.search(r"/order/(\d+)", r.headers["location"]).group(1))
    items = db.query(OrderItem).filter_by(order_id=order_id).all()
    assert any(i.product_id == rec_product and i.recommended for i in items)
    assert any(i.product_id == lokum and not i.recommended for i in items)


def test_scenario_4_declined_recommendation_is_not_offered_again(client, db):
    lokum = product_id(db, "Турски локум")
    client.post("/cart/add", data={"product_id": lokum})
    imp_id = _rec_ids(client.get("/cart").text)[0]
    declined = db.get(RecommendationImpression, imp_id).recommended_product_id
    # Кога: „Не, благодарам“
    r = client.post("/cart/decline", data={"product_id": declined}, follow_redirects=False)
    assert r.headers["location"] == "/cart"
    # Тогаш: истата препорака не се нуди повторно, кошничката е непроменета
    html = client.get("/cart").text
    shown = [db.get(RecommendationImpression, i).recommended_product_id for i in _rec_ids(html)]
    assert declined not in shown
    assert html.count('action="/cart/update"') == 3  # само една ставка (−, +, отстрани)


# ---------- машинско учење: item-item косинусна сличност (scikit-learn) ----------

def _empty_db():
    """Посебна празна база, за да не се допира демо базата на другите тестови."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_similarity_uses_sklearn_cosine():
    """A и B секогаш заедно, A и C еднаш → B е најсличен на A, со сличност меѓу 0 и 1."""
    from datetime import datetime

    from app.models import Country, Order, Product, User
    from app.services.recommendations import build_similarity, refresh_saved

    s = _empty_db()
    country = Country(code="mk", name="Македонија")
    a, b, c = (Product(name=n, price=100, country=country) for n in ("А", "Б", "В"))
    buyer = User(first_name="Тест", email="t@primer.mk")
    s.add_all([a, b, c, buyer])
    s.flush()
    baskets = [[a, b], [a, b], [a, b], [a, c], [c]]
    for basket in baskets:
        s.add(Order(user_id=buyer.id, created_at=datetime(2027, 1, 1), items=[OrderItem(product_id=p.id, quantity=1, unit_price=100) for p in basket]))
    s.commit()
    ids, sim = build_similarity(s)
    assert sim.shape == (3, 3) and abs(sim[0][0] - 1) < 1e-9
    saved = refresh_saved(s, a.id)
    assert saved[0].recommended_product_id == b.id
    scores = {r.recommended_product_id: r.score for r in saved}
    assert 0 < scores[c.id] < scores[b.id] <= 1


def test_refresh_all_without_orders_does_not_fail():
    from app.services.recommendations import refresh_all

    assert refresh_all(_empty_db()) == 0


def test_admin_can_retrain_recommendations(client):
    from helpers import ADMIN

    r = client.post("/admin/recommendations/refresh", auth=ADMIN)
    assert "Препораките се пресметани" in r.text
