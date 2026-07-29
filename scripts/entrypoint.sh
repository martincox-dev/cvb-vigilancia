#!/bin/sh
set -eu

CONFIG_PATH="${CVB_CONFIG_PATH:-/app/config/system.example.json}"
DB_PATH="${CVB_DB_PATH:-/data/cvb-vigilancia/data.sqlite3}"
SYNC_INTERVAL="${CVB_SYNC_INTERVAL_SECONDS:-60}"
HOST="${CVB_HOST:-0.0.0.0}"
PORT="${CVB_PORT:-8080}"

mkdir -p "$(dirname "$DB_PATH")"

sync_loop() {
  while true; do
    PYTHONPATH=/app/src python3 -m cvb_vigilance.sync_paj --config "$CONFIG_PATH" --db "$DB_PATH" || true
    sleep "$SYNC_INTERVAL"
  done
}

sync_loop &

exec PYTHONPATH=/app/src python3 -m cvb_vigilance.server \
  --config "$CONFIG_PATH" \
  --db "$DB_PATH" \
  --host "$HOST" \
  --port "$PORT"
