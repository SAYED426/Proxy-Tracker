#!/usr/bin/env bash
set -uo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
uv run ruff check src tests --fix
echo "--- remaining ---"
uv run ruff check src tests
