# 1. Лесна официјална Python слика
FROM python:3.12-slim

# 2. Работна папка во контејнерот
WORKDIR /app

# 3. Прво зависностите (побрз rebuild)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 4. Кодот, скриптата за миграција и пример податоците
COPY ./app ./app
COPY ./scripts ./scripts
COPY ./data ./data

# 5. Старт со $PORT што го дава Render (proxy-headers за https линковите кон Stripe)
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
