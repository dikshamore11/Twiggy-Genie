FROM python:3.13-slim
WORKDIR /srv/backend
COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install --no-cache-dir -e .
COPY backend/ ./
COPY data/ /srv/data/
ENV PYTHONUNBUFFERED=1
# Migrate and seed (idempotent upsert) before serving.
CMD ["sh", "-c", "alembic upgrade head && python -m scripts.seed && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
