FROM python:3.12-slim AS base

LABEL org.opencontainers.image.source="https://github.com/Moon-Knight13/gamefinder"
LABEL org.opencontainers.image.description="Discord bot for TTRPG game scheduling intelligence"
LABEL org.opencontainers.image.licenses="MIT"

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir .

RUN apt-get update && apt-get install -y --no-install-recommends sqlite3 && rm -rf /var/lib/apt/lists/*

COPY bot/ bot/

RUN useradd --create-home --shell /bin/bash botuser
RUN mkdir -p /app/data && chown botuser:botuser /app/data
USER botuser

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import bot" || exit 1

CMD ["python", "-m", "bot"]
