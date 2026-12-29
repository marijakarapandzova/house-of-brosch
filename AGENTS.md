# Project Context: House of Brosch – веб продавница за артисан десерти

## Domain rules
- Handmade desserts inspired by different countries, made in Skopje and delivered by courier.
- The customer picks a delivery date and time slot. Production is scheduled for the day BEFORE delivery.
- A day is closed for new orders when it reaches `DAILY_CAPACITY` orders (see `app/services/delivery.py`).
- Products stored at 8 °C or below always ship in thermal packaging.
- Recommendations: saved complementary products first, then limited editions for an upcoming holiday,
  then best sellers. Never recommend a product that is out of stock, already in the cart, declined in this
  session, or no longer available on the chosen delivery date. Maximum 3.
- Every recommendation shown, clicked or added is logged in `RecommendationImpression`.
- Order statuses follow the state diagram from homework 2: Креирана → Закажана → Подготвена за испорака →
  Во транзит → Доставена, plus Одложена and Проблематична.

## Specifications (source of truth)
- Database: follow `docs/erd.mmd` exactly. Do NOT invent new columns or rename attributes.
- Classes and service methods: follow `docs/class-diagram.puml`.
- Behaviour: `docs/user-stories.md` (Given / When / Then). Every scenario has a pytest test.

## Tech stack
- Python 3.11+, FastAPI, SQLAlchemy 2, Jinja2 templates, pytest.
- Database: PostgreSQL in production (`DATABASE_URL`), SQLite file locally when `DATABASE_URL` is not set.
- UI text is in Macedonian. Styles live in `app/static/style.css` (House of Brosch design from the mockups).

## Structure
- `app/models.py` – ORM models, one class per ERD entity.
- `app/services/` – business logic: recommendations, delivery, payments (Stripe Checkout), reports, auth (bcrypt),
  courier (REST client), notifications (Brevo), reviews, migration (Pandas). Routes stay thin.
- `app/courier_api.py` – mock courier REST API used when `COURIER_API_URL` is not set.
- `scripts/migrate.py` – command-line migration from Excel (`data/stari_naracki.xlsx`).
- `app/main.py` – routes. `app/templates/` – pages. `app/seed.py` – demo data.
- `tests/` – pytest; `tests/conftest.py` builds a fresh in-memory database for each test.

## Rules
- Never hardcode secrets. Read `DATABASE_URL`, `STRIPE_SECRET_KEY`, `BREVO_API_KEY`, `ADMIN_PASSWORD`, `SECRET_KEY`
  from the environment (`.env` locally, Environment Variables on Render). Card data never touches our server.
- Prices are whole denars (int). Dates use the demo clock `today()` from `app/clock.py`, never `date.today()` directly.
- Run `pytest` before every commit; all tests must pass.
- Use 4-space indentation and type hints on service functions.
