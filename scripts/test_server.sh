#!/usr/bin/env bash
# Smoke-test the running server end to end.
set -uo pipefail
BASE="${BASE:-http://127.0.0.1:8811}"
ADDR="${ADDR:-0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2}"
CHAIN="${CHAIN:-1}"

echo "--- health ---"
curl -s -o /dev/null -w "  %{http_code} %{time_total}s\n" "$BASE/health"

echo "--- dashboard ---"
curl -s -o /dev/null -w "  %{http_code} %{time_total}s\n" "$BASE/"

echo "--- proxy page (chain=$CHAIN addr=$ADDR) ---"
curl -s -o /tmp/pt_proxy.html -w "  %{http_code} %{time_total}s  %{size_download} bytes\n" \
  --max-time 240 "$BASE/proxy/$CHAIN/$ADDR"

echo "--- proxy page (cached, second hit) ---"
curl -s -o /dev/null -w "  %{http_code} %{time_total}s\n" --max-time 60 "$BASE/proxy/$CHAIN/$ADDR"

echo "--- extracted markers ---"
grep -o 'Implementation timeline' /tmp/pt_proxy.html | head -1
grep -oE 'Upgraded\(address\)' /tmp/pt_proxy.html | head -1
grep -c 'tl-addr' /tmp/pt_proxy.html || true
