import os
import tempfile

import pytest

# Изолација од .env: тестовите никогаш не одат кон вистински Stripe, Brevo, Google или курир.
# Мора да стои пред секој import од app (database.py го чита .env со setdefault).
os.environ["STRIPE_SECRET_KEY"] = ""
os.environ["BREVO_API_KEY"] = ""
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""
os.environ["COURIER_API_URL"] = ""

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DEMO_TODAY"] = "2027-03-01"

from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def _started():
    with TestClient(app):  # startup: табели + тест податоци
        yield


@pytest.fixture
def client(_started):
    """Нов клиент = нов купувач со празна кошничка."""
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _restore_catalog(_started):
    """Секој тест почнува со истата залиха и истиот каталог (тестовите не си пречат еден на друг)."""
    from app.models import Product
    s = SessionLocal()
    snapshot = {p.id: (p.stock, p.active, p.price) for p in s.query(Product).all()}
    s.close()
    yield
    s = SessionLocal()
    for p in s.query(Product).all():
        if p.id in snapshot:
            p.stock, p.active, p.price = snapshot[p.id]
    s.commit()
    s.close()


@pytest.fixture
def db(_started):
    s = SessionLocal()
    yield s
    s.close()


def product_id(db, name):
    from app.models import Product
    return db.query(Product).filter(Product.name == name).one().id
