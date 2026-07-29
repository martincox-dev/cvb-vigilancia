FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY src /app/src
COPY config /app/config
COPY README.md pyproject.toml /app/
COPY scripts /app/scripts

RUN chmod +x /app/scripts/entrypoint.sh

ENV CVB_CONFIG_PATH=/app/config/system.example.json
ENV CVB_DB_PATH=/data/cvb-vigilancia/data.sqlite3
ENV CVB_SYNC_INTERVAL_SECONDS=60

EXPOSE 8080

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
