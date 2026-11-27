"""Probe: external_libraries metadata + git availability for dependency install."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess

import httpx

BS = "https://eth.blockscout.com"
ADDRS = [
    "0x728a138a4823392c2efa55e028d434f526fe03cf",
    "0xfcc00a1e250644d89af0df661bc6f04891e21585",
]


async def main() -> None:
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        for addr in ADDRS:
            r = await client.get(f"{BS}/api/v2/smart-contracts/{addr}")
            body = r.json()
            print(f"=== {addr} ({body.get('name')}) ===")
            print("  external_libraries:", json.dumps(body.get("external_libraries"))[:600])
            print("  compiler_settings keys:", list((body.get("compiler_settings") or {}).keys()))
            cs = body.get("compiler_settings") or {}
            print("  remappings:", json.dumps(cs.get("remappings"))[:400])
            print("  libraries:", json.dumps(cs.get("libraries"))[:300])
            print()

    env = dict(os.environ)
    env["PATH"] = os.path.expanduser("~/.foundry/bin") + ":" + env.get("PATH", "")
    for tool in ("git", "forge"):
        proc = subprocess.run(["which", tool], capture_output=True, text=True, env=env)
        print(tool, "->", proc.stdout.strip() or "NOT FOUND")


if __name__ == "__main__":
    asyncio.run(main())
