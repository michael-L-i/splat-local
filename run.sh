#!/usr/bin/env bash
#   ./run.sh           start the app
#   ./run.sh doctor    check that every tool it needs works
set -euo pipefail
cd "$(dirname "$0")"

[[ -x .venv/bin/python ]] || { echo "Not set up yet. Run: ./setup.sh"; exit 1; }

if [[ "${1:-}" == doctor ]]; then
  exec .venv/bin/python -m server.doctor
fi

# Open tabs hold an event stream that never ends by itself, so Ctrl-C needs a deadline.
exec .venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port "${PORT:-8000}" \
  --timeout-graceful-shutdown 2
