# syntax=docker/dockerfile:1.7
# Co-PM API. Build from the repository root:  docker compose build api
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
# Optional build secret "ca": lets a build behind a TLS-inspecting proxy trust it. Secrets are mounted for this
# step only and are never written to an image layer. Normal builds don't need it.
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install -r backend/requirements.txt

COPY packs/ packs/
COPY backend/alembic.ini backend/alembic.ini
COPY backend/app/ backend/app/

# Non-root: the app runs as uid/gid 10001 (override with PM_UID/PM_GID in .env). It owns only /data.
RUN groupadd --system --gid 10001 pm \
 && useradd --system --uid 10001 --gid 10001 --home-dir /data --no-create-home --shell /usr/sbin/nologin pm \
 && mkdir -p /data && chown 10001:10001 /data && chmod 750 /data
USER 10001:10001

ENV PM_HOME=/data PM_PACKS_DIR=/app/packs
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=6 \
  CMD python -c "import sys,urllib.request; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status != 200)"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-server-header", "--no-proxy-headers"]
