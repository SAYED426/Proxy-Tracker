#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
uv sync --extra dev
echo "=== sync ok ==="
uv run python -c "import fastapi, httpx, sqlalchemy, eth_utils; print('imports ok')"
