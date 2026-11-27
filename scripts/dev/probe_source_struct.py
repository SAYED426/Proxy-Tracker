"""Probe: Blockscout v2 source payload structure + forge solc availability."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess

import httpx

POOL_IMPL = "0xfcc00a1e250644d89af0df661bc6f04891e21585"
BS = "https://eth.blockscout.com"


async def main() -> None:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        r = await client.get(f"{BS}/api/v2/smart-contracts/{POOL_IMPL}")
        body = r.json()

        print("=== top-level keys ===")
        print(sorted(body.keys()))

        print("\n=== file_path / language ===")
        print("file_path:", body.get("file_path"))
        print("language:", body.get("language"))

        print("\n=== additional_sources[0] keys ===")
        additional = body.get("additional_sources") or []
        if additional:
            print(sorted(additional[0].keys()))
            print(json.dumps({k: (str(v)[:80] if k != "source_code" else f"<{len(v or '')} chars>")
                              for k, v in additional[0].items()}, indent=2))

        print("\n=== source_code head ===")
        print((body.get("source_code") or "")[:400])

        print("\n=== imports in source_code ===")
        import re

        for m in re.findall(r'import\s+.*?from\s+"([^"]+)"', body.get("source_code") or ""):
            print("  ", m)

    print("\n=== forge solc availability ===")
    env = dict(os.environ)
    env["PATH"] = os.path.expanduser("~/.foundry/bin") + ":" + env.get("PATH", "")
    proc = subprocess.run(["forge", "--version"], capture_output=True, text=True, env=env)
    print(proc.stdout.strip())
    proc = subprocess.run(["forge", "config"], capture_output=True, text=True, env=env)
    for line in (proc.stdout or "").splitlines():
        if "solc" in line.lower() or "auto_detect" in line.lower():
            print("  ", line.strip())


if __name__ == "__main__":
    asyncio.run(main())
