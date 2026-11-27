#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
exec uv run uvicorn proxy_tracker.api:app --host 0.0.0.0 --port "${PORT:-8811}" --log-level info \
  --reload-dir src --reload-exclude 'data/*' "$@"
