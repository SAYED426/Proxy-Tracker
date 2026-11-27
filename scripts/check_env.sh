#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
echo "=== cwd ==="
pwd
echo "=== python ==="
python3 --version
echo "=== uv ==="
uv --version
echo "=== rpc reachability ==="
for url in \
  https://ethereum-rpc.publicnode.com \
  https://eth.llamarpc.com \
  https://rpc.ankr.com/eth \
  https://cloudflare-eth.com \
  https://arb1.arbitrum.io/rpc
do
  printf '%-42s ' "$url"
  curl -s -m 12 -X POST "$url" \
    -H 'content-type: application/json' \
    -d '{"jsonrpc":"2.0","id":1,"method":"eth_blockNumber","params":[]}' \
    | head -c 200
  echo
done
echo "=== foundry ==="
which forge cast 2>/dev/null || echo "forge not on PATH"
ls ~/.foundry/bin 2>/dev/null | head
