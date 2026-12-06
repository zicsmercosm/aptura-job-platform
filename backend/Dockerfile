FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN useradd --create-home app && chown -R app /app
USER app
EXPOSE 8000
# api: migrate, seed demo data only when SEED_DEMO=1 (compose sets it), serve. The worker overrides the command.
CMD ["sh", "-c", "alembic upgrade head && python -m seed && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
