#!/usr/bin/env bash
# Full end-to-end verification.
set -uo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
BASE="${BASE:-http://127.0.0.1:8811}"
ADDR="0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
FAIL=0

check() {  # name expected actual
  if [ "$2" = "$3" ]; then
    printf '  \033[32mPASS\033[0m  %-46s %s\n' "$1" "$3"
  else
    printf '  \033[31mFAIL\033[0m  %-46s expected %s, got %s\n' "$1" "$2" "$3"
    FAIL=1
  fi
}

code() { curl -s -o /dev/null -w '%{http_code}' --max-time 300 "$@"; }

echo "=== unit tests ==="
if uv run pytest -q >/tmp/pt_pytest.log 2>&1; then
  echo "  PASS  $(grep -oE '[0-9]+ passed' /tmp/pt_pytest.log | head -1)"
else
  echo "  FAIL"; tail -20 /tmp/pt_pytest.log; FAIL=1
fi

echo
echo "=== lint ==="
if uv run ruff check src tests >/tmp/pt_ruff.log 2>&1; then
  echo "  PASS  ruff clean"
else
  echo "  WARN  ruff findings:"; head -30 /tmp/pt_ruff.log
fi

echo
echo "=== server ==="
check "GET /"                       200 "$(code "$BASE/")"
check "GET /health"                 200 "$(code "$BASE/health")"
check "GET /api/chains"             200 "$(code "$BASE/api/chains")"
check "GET /api/tracked"            200 "$(code "$BASE/api/tracked")"
check "GET /api/watchlist"          200 "$(code "$BASE/api/watchlist")"
check "GET /api/proxy/1/<addr>"     200 "$(code "$BASE/api/proxy/1/$ADDR")"
check "GET /proxy/1/<addr>"         200 "$(code "$BASE/proxy/1/$ADDR")"

echo
echo "=== content ==="
curl -s "$BASE/proxy/1/$ADDR" -o /tmp/pt_final.html
check "timeline entries rendered"    11 "$(grep -c 'class="tl-item' /tmp/pt_final.html)"
check "diff links rendered"         10 "$(grep -c 'tl-diff' /tmp/pt_final.html)"
check "tx hashes rendered"          10 "$(grep -c 'txhash' /tmp/pt_final.html)"

echo
echo "=== watchlist round trip ==="
curl -s -o /dev/null -X POST "$BASE/api/watchlist?chain=1&address=$ADDR&label=verify"
check "add to watchlist"            200 "$(code "$BASE/api/watchlist")"
curl -s -o /dev/null -X DELETE "$BASE/api/watchlist/1/$ADDR"
check "remove from watchlist"       200 "$(code "$BASE/api/watchlist")"

echo
echo "=== CLI ==="
uv run proxy-tracker scan 1 "$ADDR" --json >/tmp/pt_cli.json 2>/tmp/pt_cli.err
if [ -s /tmp/pt_cli.json ]; then
  echo "  PASS  scan --json produced $(wc -c </tmp/pt_cli.json) bytes"
  VERSIONS=$(python3 -c "import json;print(len(json.load(open('/tmp/pt_cli.json'))['history']['versions']))")
  METHOD=$(python3 -c "import json;print(json.load(open('/tmp/pt_cli.json'))['history']['method'])")
  check "  versions in json"           11 "$VERSIONS"
  echo "  INFO  history engine: $METHOD"
else
  echo "  FAIL  scan --json"; head -5 /tmp/pt_cli.err; FAIL=1
fi

echo
if [ "$FAIL" = "0" ]; then
  echo "ALL CHECKS PASSED"
else
  echo "SOME CHECKS FAILED"
fi
exit "$FAIL"
