#!/bin/sh
set -eu

CONFIG_PATH="${CVB_CONFIG_PATH:-/app/config/system.example.json}"
DB_PATH="${CVB_DB_PATH:-/data/cvb-vigilancia/data.sqlite3}"
SYNC_INTERVAL="${CVB_SYNC_INTERVAL_SECONDS:-60}"
HOST="${CVB_HOST:-0.0.0.0}"
PORT="${CVB_PORT:-8080}"
CONFIG_TEMPLATE_PATH="${CVB_CONFIG_TEMPLATE_PATH:-/app/config/system.bunny.json.example}"

mkdir -p "$(dirname "$DB_PATH")"
export PYTHONPATH=/app/src

if [ ! -f "$CONFIG_PATH" ] && [ -f "$CONFIG_TEMPLATE_PATH" ]; then
  mkdir -p "$(dirname "$CONFIG_PATH")"
  cp "$CONFIG_TEMPLATE_PATH" "$CONFIG_PATH"
fi

sync_loop() {
  while true; do
    python3 -m cvb_vigilance.sync_paj --config "$CONFIG_PATH" --db "$DB_PATH" || true
    sleep "$SYNC_INTERVAL"
  done
}

if [ "${CVB_SYNC_ENABLED:-true}" = "true" ]; then
  sync_loop &
fi

exec python3 -m cvb_vigilance.server \
  --config "$CONFIG_PATH" \
  --db "$DB_PATH" \
  --host "$HOST" \
  --port "$PORT"
