#!/usr/bin/env bash
set -euo pipefail

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8001}"

echo "Starting analytics API on http://${HOST}:${PORT}"
python -m uvicorn analytics_api:app --host "${HOST}" --port "${PORT}" --reload
