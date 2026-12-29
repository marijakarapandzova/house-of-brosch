# House of Brosch – веб продавница за артисан десерти

Прототип за третата домашна работа по Дизајн на информациски системи. Рачно правени слатки инспирирани од различни земји, со закажана достава во Скопје.

## Што работи

| Група од првата домашна | Каде | Технологија |
|---|---|---|
| Каталог на производи (мапа, земји, пребарување, филтер „без алерген“, страница за производ со рецензии, повеќе фотографии, архивирање/бришење, управување со земји) | `/`, `/product/{id}`, админ: `/admin/products`, `/admin/countries` | FastAPI, SQLAlchemy, PostgreSQL |
| Кориснички профили (регистрација, најава, најава со Google, адреси, историја на нарачки, пасош за десерти, купони, смена на лозинка) | `/register`, `/login`, `/login/google`, `/profile` | FastAPI сесии, bcrypt, OAuth2 (Authlib) |
| Кошничка и нарачки (залиха, рок, капацитет по ден, статуси) | `/cart`, `/checkout/delivery`, REST: `/api/cart`, `/api/orders`, документација `/docs` | FastAPI REST API, SQLAlchemy трансакции (заклучување на залихата, rollback) |
| Плаќање (картичка, купони, цена со достава и пакување, сметка) | `/checkout/payment`, `/order/<id>/invoice` | Stripe Checkout; без клуч симулација |
| Достава (датум и термин, изработка ден пред тоа, термо-пакување, пакување за подарок, следење) | `/checkout/delivery`, `/order/<id>`, `/courier-api/*` | httpx клиент кон курирско REST API (мок-сервис во апликацијата) |
| Препорака (комплементарни според кошничката и историјата, лимитирано издание за празник, најпродавани; бележење прикази) | `/cart`, `app/services/recommendations.py`, админ: „Пресметај ги препораките одново“ | Python, scikit-learn (item-item косинусна сличност) |
| Попусти за лојални купувачи (дрво на одлуки од ДЗ2: „Добредојде назад“ 15 %, лојалност 10 % или 15 % пред празник) | `/profile`, `app/services/loyalty.py` | Python, Brevo |
| Рецензии и поддршка (оценка по доставата, пријава за оштетена пратка со купон, е-пошта) | `/order/<id>`, `/admin/orders`, `/admin/emails` | Brevo API; без клуч лог |
| Миграција на податоци (Excel, дупликати, грешки) | `/admin/migration`, `python -m scripts.migrate` | Python, Pandas |
| Извештаи Р1–Р4 | `/admin` | — |

**Демо сметки:** купувач `marija.petrovska@gmail.com` / `marija2027`; админ `admin` / `ADMIN_PASSWORD` (`brosch2027`).
**Тест плаќање:** картичка `4242 4242 4242 4242`, кој било иден датум и CVC. **Купони:** `KUPON10`, `DOBREDOJDE15` (само за мигрирани купувачи), плус лични купони што апликацијата ги дава сама.
Демото „живее“ на **1 март 2027**, недела пред 8 март (`DEMO_TODAY`). Тест податоците (октомври 2026 – февруари 2027) служат за извештаите.

## Спецификации

- `docs/erd.mmd` – ERD од втората домашна со додатоците од третата
- `docs/class-diagram.puml` – класниот дијаграм
- `docs/user-stories.md` – корисничката сторија за препораката; секое сценарио има тест во `tests/test_recommendations.py`
- `AGENTS.md` – правила за проектот за AI агенти; `.claude/skills/implement-endpoint/` – skill за нови рути

## Локално

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env               # и внеси STRIPE_SECRET_KEY (незадолжително)
uvicorn app.main:app --reload      # http://localhost:8000
pytest -q                           # тестовите
python -m scripts.migrate data/stari_naracki.xlsx   # миграција од командна линија
```

Без `DATABASE_URL` се користи SQLite датотека; тест податоците се внесуваат при првото стартување.

## Deployment (Neon + Render)

1. **Neon:** најава со GitHub → New project → копирај го *Connection string*.
2. **Render:** најава со GitHub → New → Web Service → овој репозиториум. Render го користи `Dockerfile`.
3. Environment variables: `DATABASE_URL` = connection string од Neon, `STRIPE_SECRET_KEY` (sk_test_…), `ADMIN_PASSWORD`, `SECRET_KEY`, по желба `BREVO_API_KEY`.
4. Deploy. Секој `git push` на `main` прави нов deploy.

## Технологии

Python 3.12, FastAPI, SQLAlchemy 2, Jinja2, PostgreSQL (Neon), Stripe, Brevo, Pandas, bcrypt, httpx, pytest, Docker, Render.
