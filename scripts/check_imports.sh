#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
uv run python -c "import proxy_tracker.api, proxy_tracker.cli, proxy_tracker.service; print('all modules import ok')"
