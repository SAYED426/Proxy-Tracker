#!/usr/bin/env bash
# Run a python file inside the project venv: scripts/py.sh <file.py> [args...]
set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
exec uv run python "$@"
