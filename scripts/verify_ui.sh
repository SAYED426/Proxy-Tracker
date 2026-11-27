#!/usr/bin/env bash
# Verify the rendered HTML contains what it should.
set -uo pipefail
BASE="${BASE:-http://127.0.0.1:8811}"
ADDR="${ADDR:-0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2}"
CHAIN="${CHAIN:-1}"

curl -s "$BASE/proxy/$CHAIN/$ADDR" -o /tmp/pt_proxy.html
echo "=== proxy page ==="
echo "  size:            $(wc -c < /tmp/pt_proxy.html) bytes"
echo "  timeline items:  $(grep -c 'class=\"tl-item' /tmp/pt_proxy.html)"
echo "  impl addresses:  $(grep -c 'tl-addr' /tmp/pt_proxy.html)"
echo "  diff links:      $(grep -c 'tl-diff' /tmp/pt_proxy.html)"
echo "  tx hashes:       $(grep -c 'txhash' /tmp/pt_proxy.html)"
echo "  'current' chip:  $(grep -c 'chip up' /tmp/pt_proxy.html)"
echo "  warnings:        $(grep -c '<li>' /tmp/pt_proxy.html)"
echo "--- first timeline entry ---"
grep -A12 'class="tl-item' /tmp/pt_proxy.html | head -16

LINK=$(grep -oE '/diff/[0-9]+/0x[0-9a-f]{40}/0x[0-9a-f]{40}' /tmp/pt_proxy.html | head -1)
BEFORE=$(echo "$LINK" | cut -d/ -f4)
AFTER=$(echo "$LINK" | cut -d/ -f5)
echo "=== diff page ($BEFORE -> $AFTER) ==="
if [ -n "$BEFORE" ]; then
  curl -s "$BASE/diff/$CHAIN/$BEFORE/$AFTER" -o /tmp/pt_diff.html
  echo "  status size:     $(wc -c < /tmp/pt_diff.html) bytes"
  echo "  selectors added: $(grep -c 'sel-list' /tmp/pt_diff.html)"
  echo "  risk notes:      $(grep -c 'class=\"chip up\"\|class=\"chip down\"' /tmp/pt_diff.html)"
  grep -oE '<h3 class="(added|removed)">[^<]*' /tmp/pt_diff.html
else
  echo "  (no diff links found)"
fi

echo
echo "=== API ==="
echo "  /api/proxy:  $(curl -s -o /dev/null -w '%{http_code} %{time_total}s' "$BASE/api/proxy/$CHAIN/$ADDR")"
echo "  /api/chains: $(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/chains")"
echo "  /api/diff:   $(curl -s -o /dev/null -w '%{http_code} %{time_total}s' "$BASE/api/diff/$CHAIN/$BEFORE/$AFTER")"
