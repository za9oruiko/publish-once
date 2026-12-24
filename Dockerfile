FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
COPY --from=uv /uv /bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/app/.venv/bin:$PATH
ENV PLAYWRIGHT_BROWSERS_PATH=/browsers HOME=/tmp
COPY pyproject.toml uv.lock ./
# The browser draws the slides. Its installer needs libatomic, which the slim image does not have.
RUN uv sync --frozen --no-dev --no-cache \
    && apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
COPY settings.toml ./
COPY publish_once publish_once
COPY lab lab
RUN mkdir data && chown 10001:10001 data
USER 10001:10001
ENV HOST=0.0.0.0
CMD ["python", "-m", "publish_once", "serve"]
