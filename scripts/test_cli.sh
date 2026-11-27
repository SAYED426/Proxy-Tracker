#!/usr/bin/env bash
# Exercise the CLI surface.
set -uo pipefail
export PATH="$HOME/.local/bin:$HOME/.foundry/bin:$PATH"
cd /home/naroww/proxy-tracker
ADDR="0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"

echo "=========== chains ==========="
uv run proxy-tracker chains 2>&1 | head -12

echo
echo "=========== config ==========="
uv run proxy-tracker config 2>&1 | tail -12

echo
echo "=========== scan ==========="
uv run proxy-tracker scan 1 "$ADDR" 2>&1 | tail -32

echo
echo "=========== watch / list ==========="
uv run proxy-tracker watch 1 "$ADDR" --label "Aave V3 Pool" --note "reference protocol" 2>&1 | tail -3
uv run proxy-tracker list 2>&1 | tail -16

echo
echo "=========== diff ==========="
uv run proxy-tracker diff 1 \
  0xfcc00a1e250644d89af0df661bc6f04891e21585 \
  0xf1cd4193bbc1ad4a23e833170f49d60f3d35a621 2>&1 | tail -28
