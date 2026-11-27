#!/usr/bin/env bash
set -uo pipefail
cd /home/naroww/proxy-tracker
echo "=== project ==="
find . -path ./.venv -prune -o -path ./data -prune -o -path ./.git -prune -o -type f -print \
  | grep -vE '__pycache__|\.pyc|uv\.lock' | sort | sed 's|^\./||'
echo
echo "=== source size ==="
wc -l src/proxy_tracker/*.py | sort -n
echo
echo "=== web ==="
wc -l src/proxy_tracker/web/templates/*.html src/proxy_tracker/web/static/*
echo
echo "=== tests ==="
wc -l tests/*.py
