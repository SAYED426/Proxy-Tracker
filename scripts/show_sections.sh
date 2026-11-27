#!/usr/bin/env bash
set -uo pipefail
FILE="${1:-/tmp/pt_diff.html}"
echo "=== headings ==="
grep -oE '<h2>[^<]*</h2>' "$FILE"
grep -oE '<h3 class="[a-z]+">[^<]*' "$FILE"
echo
echo "=== fact labels and chips ==="
grep -oE 'fact-label">[^<]*' "$FILE"
grep -oE 'chip (up|down|warn|fixed|kind)">[^<]*' "$FILE"
echo
echo "=== risk notes ==="
grep -oE '<li>[^<]{10,200}' "$FILE" | head -8
