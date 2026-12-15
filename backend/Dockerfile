FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

RUN groupadd --system nemesis && useradd --system --gid nemesis --home /app nemesis

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY nemesis ./nemesis
# Artifact + workspace storage (mounted as a volume in docker-compose.yml).
RUN mkdir -p /app/var && chown nemesis:nemesis /app/var

USER nemesis
EXPOSE 8000
# Apply migrations, then serve. No agent process gets the Docker socket or host terminal.
CMD ["sh", "-c", "alembic upgrade head && uvicorn --factory nemesis.main:create_app --host 0.0.0.0 --port 8000"]
