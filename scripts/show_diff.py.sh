#!/usr/bin/env bash
set -uo pipefail
BASE="${BASE:-http://127.0.0.1:8811}"
curl -s "$BASE/api/diff/1/0xfcc00a1e250644d89af0df661bc6f04891e21585/0xf1cd4193bbc1ad4a23e833170f49d60f3d35a621" \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(json.dumps({k:v for k,v in d.items() if k!='before' and k!='after'}, indent=2)); print('before:', {k:v for k,v in d['before'].items() if k!='selectors'}); print('after:', {k:v for k,v in d['after'].items() if k!='selectors'})"
