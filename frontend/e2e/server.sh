#!/usr/bin/env bash
# Playwright E2E 用的后端：独立临时 DATA_DIR + 端口 8011 + 假流水线（tests/e2e_app.py）
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

export DATA_DIR="$(mktemp -d "${TMPDIR:-/tmp}/dream-e2e.XXXXXX")"
# 用例断言写死了 ark / doubao 那套角色，所以读冻结的测试配置，而不是用户随时会改的
# config/models.json；同时覆盖掉 .env 里的真实 Key，E2E 进程里不该有真实凭据。
export CONFIG_PATH="$ROOT/backend/tests/fixtures/models.json"
export ARK_API_KEY="e2e-dummy-key"
export PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}"
exec "$ROOT/backend/.venv/bin/uvicorn" e2e_app:app \
  --app-dir "$ROOT/backend/tests" \
  --host 127.0.0.1 --port 8011 --log-level warning
