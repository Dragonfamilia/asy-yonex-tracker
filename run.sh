#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if command -v uv >/dev/null 2>&1; then
  PY="$(uv python find 3.14 2>/dev/null || uv python find 2>/dev/null || true)"
else
  PY=""
fi
if [ -z "${PY:-}" ]; then
  PY="$(command -v python3 || command -v python)"
fi

"$PY" -m unittest discover -s backend/tests -t backend
"$PY" backend/scripts/run_monitor.py "$@"
