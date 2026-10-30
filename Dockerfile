FROM python:3.12-slim

# uid/gid del usuario no privilegiado. Por defecto 1000:1000, el usuario habitual
# del host, para que el bind mount ./data/outputs (APP_OUTPUT_DIR) sea escribible
# en un clon limpio. Si el host usa otro uid/gid: APP_UID/APP_GID (ver README).
ARG APP_UID=1000
ARG APP_GID=1000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_HOME=/app

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-dev.txt ./
RUN pip install --upgrade pip && pip install -r requirements-dev.txt

COPY app ./app
COPY scripts ./scripts
COPY tests ./tests
COPY pyproject.toml .
RUN groupadd --gid "${APP_GID}" appuser \
    && useradd --uid "${APP_UID}" --gid appuser --create-home --shell /usr/sbin/nologin appuser \
    && mkdir -p /data/outputs \
    && chown -R appuser:appuser /app /data

USER appuser
EXPOSE 8000 9100
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
