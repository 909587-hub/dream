#!/usr/bin/env bash
# Playwright E2E 用的后端：独立临时 DATA_DIR + 端口 8011 + 假流水线（tests/e2e_app.py）
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

export DATA_DIR="$(mktemp -d "${TMPDIR:-/tmp}/dream-e2e.XXXXXX")"
export PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}"
exec "$ROOT/backend/.venv/bin/uvicorn" e2e_app:app \
  --app-dir "$ROOT/backend/tests" \
  --host 127.0.0.1 --port 8011 --log-level warning
