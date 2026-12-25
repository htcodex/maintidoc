# Deux images : « leger » (serveur MCP, interface) et « api » (recherche et agent, avec PyTorch CPU).
FROM python:3.13-slim-bookworm AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 PYTHONPATH=/app/src
WORKDIR /app
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data/index /home/app/.cache/huggingface /home/app/.EasyOCR \
    && chown -R app /app /home/app

FROM base AS leger
COPY requirements-leger.txt .
RUN pip install --no-cache-dir -r requirements-leger.txt
COPY config config
COPY data/fixtures data/fixtures
COPY corpus/images corpus/images
COPY src src
USER app

FROM base AS api
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config config
COPY prompts prompts
COPY data/fixtures data/fixtures
COPY corpus corpus
COPY eval eval
COPY scripts scripts
COPY src src
RUN chown -R app /app/data /app/eval
USER app
