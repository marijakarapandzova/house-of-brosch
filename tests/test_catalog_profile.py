"""Каталог (пребарување, страница за производ, фотографии, бришење) и уредување на профил."""
from markupsafe import escape

from app.models import Product, User
from app.services import catalog
from conftest import product_id
from helpers import ADMIN

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000000000200015e2c0b8d0000000049454e44ae426082")


def test_search_by_name_country_and_allergen(client, db):
    names = lambda html: [p.name for p in db.query(Product).all() if f">{escape(p.name)}</a>" in html]
    assert names(client.get("/?q=баклава").text) == ["Баклава со ф'стаци"]
    assert set(names(client.get("/?q=јапонија").text)) == {"Мочи", "Дорајаки"}
    without_nuts = client.get("/?without=ореви").text
    assert ">Турски локум</a>" not in without_nuts and ">Мочи</a>" in without_nuts
    assert "Нема слатки" in client.get("/?q=пица").text


def test_product_page_shows_details_and_reviews(client, db):
    html = client.get(f"/product/{product_id(db, 'Турски локум')}").text
    assert "Рецензии" in html and "Додај во кошничка" in html and "Рок на траење" in html


def test_admin_uploads_several_photos_and_they_are_served(client, db):
    """ДЗ2: „фотографии“ е повеќевредносен атрибут — производот има повеќе фотографии, едната е главна."""
    from app.models import ProductPhoto

    form = {"product_id": "0", "name": "Тест торта", "country_id": "1", "price": "200", "stock": "5"}
    client.post("/admin/products", data=form, auth=ADMIN)
    pid = product_id(db, "Тест торта")
    form["product_id"] = str(pid)
    JPG = b"\xff\xd8\xff\xe0fake-jpeg"
    client.post("/admin/products", data=form, auth=ADMIN,
                files=[("photos", ("a.png", PNG, "image/png")), ("photos", ("b.jpg", JPG, "image/jpeg"))])
    photos = db.query(ProductPhoto).filter_by(product_id=pid).order_by(ProductPhoto.position).all()
    assert [ph.content_type for ph in photos] == ["image/png", "image/jpeg"]
    main = client.get(f"/product/{pid}/photo")
    assert main.status_code == 200 and main.content == PNG
    second = client.get(f"/product/{pid}/photo/{photos[1].id}")
    assert second.headers["content-type"] == "image/jpeg" and second.content == JPG
    page = client.get(f"/product/{pid}").text
    assert page.count('class="thumb"') == 2
    # втората станува главна, првата се брише
    client.post("/admin/products", data={**form, "main_photo_id": str(photos[1].id), "delete_photo": str(photos[0].id)}, auth=ADMIN)
    db.expire_all()
    left = db.query(ProductPhoto).filter_by(product_id=pid).all()
    assert len(left) == 1 and left[0].position == 0
    assert client.get(f"/product/{pid}/photo").content == JPG
    bad = client.post("/admin/products", data=form, files=[("photos", ("m.gif", b"GIF89a", "image/gif"))], auth=ADMIN, follow_redirects=True)
    assert "JPG, PNG или WebP" in bad.text


def test_delete_never_ordered_product_and_archive_ordered(client, db):
    client.post("/admin/products", data={"name": "Нов колач", "country_id": "1", "price": "100", "stock": "5"}, auth=ADMIN)
    new_id = product_id(db, "Нов колач")
    client.post(f"/admin/products/{new_id}/delete", auth=ADMIN)
    db.expire_all()
    assert db.get(Product, new_id) is None
    sut = product_id(db, "Сутлијаш")
    client.post(f"/admin/products/{sut}/delete", auth=ADMIN)
    db.expire_all()
    assert db.get(Product, sut).active is False
    assert ">Сутлијаш</a>" not in client.get("/").text
    assert client.get(f"/product/{sut}").status_code == 404
    client.post(f"/admin/products/{sut}/restore", auth=ADMIN)
    db.expire_all()
    assert db.get(Product, sut).active is True


def test_profile_edit_address_and_password(client, db):
    client.post("/register", data={"first_name": "Тест", "email": "profil@primer.mk", "password": "pocetna123"})
    client.post("/profile", data={"first_name": "Тамара", "last_name": "Тест", "phone": "070 000 111"})
    client.post("/profile/address", data={"street": "ул. Нова 5", "city": "Битола", "postal_code": "7000"})
    html = client.get("/profile").text
    assert 'value="Тамара"' in html and "ул. Нова 5" in html
    client.post("/profile/password", data={"current": "pocetna123", "new": "novata12345"})
    client.post("/logout")
    assert client.post("/login", data={"email": "profil@primer.mk", "password": "novata12345"}, follow_redirects=False).headers["location"] == "/profile"
    assert db.query(User).filter_by(email="profil@primer.mk").one().first_name == "Тамара"


def test_admin_add_country_appears_in_products_and_homepage(client, db):
    from app.models import Country, Product

    r = client.post("/admin/countries", data={"name": "Италија", "city": "Рим", "code": "it", "color": "#FF0000"}, auth=ADMIN, follow_redirects=True)
    assert "Зачувано: Италија" in r.text

    db.expire_all()
    italy = db.query(Country).filter_by(code="it").first()
    assert italy is not None

    admin_page = client.get("/admin/countries", auth=ADMIN).text
    assert "Италија" in admin_page and "Рим" in admin_page

    products_page = client.get("/admin/products", auth=ADMIN).text
    assert ">Италија</option>" in products_page

    home = client.get("/").text
    assert "Италија" not in home

    client.post("/admin/products", data={"name": "Панетоне", "country_id": str(italy.id), "price": "500", "stock": "10"}, auth=ADMIN)
    home = client.get("/").text
    assert "Италија" in home


def test_admin_duplicate_country_code_rejected(client, db):
    r = client.post("/admin/countries", data={"name": "Македонија 2", "city": "Скопје", "code": "mk", "color": "#000000"}, auth=ADMIN, follow_redirects=True)
    assert "Овој код веќе постои" in r.text


def test_admin_unknown_country_code_rejected(client, db):
    r = client.post("/admin/countries", data={"name": "Тест", "city": "Тест", "code": "xx", "color": "#000000"}, auth=ADMIN, follow_redirects=True)
    assert "Непознат ISO код" in r.text


def test_admin_cannot_delete_country_with_products(client, db):
    from app.models import Country, Product

    mk = db.query(Country).filter_by(code="mk").first()

    r = client.post(f"/admin/countries/{mk.id}/delete", auth=ADMIN, follow_redirects=True)
    assert "има производи" in r.text

    db.expire_all()
    assert db.query(Country).filter_by(code="mk").first() is not None


def test_admin_can_delete_empty_country(client, db):
    from app.models import Country

    client.post("/admin/countries", data={"name": "Нов Зеланд", "city": "Окланд", "code": "nz", "color": "#0000FF"}, auth=ADMIN)
    nz = db.query(Country).filter_by(code="nz").first()

    r = client.post(f"/admin/countries/{nz.id}/delete", auth=ADMIN, follow_redirects=True)
    assert "Избришана" in r.text

    db.expire_all()
    assert db.query(Country).filter_by(code="nz").first() is None
