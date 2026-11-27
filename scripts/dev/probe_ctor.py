"""Probe: Blockscout constructor_args + creation_bytecode for original implementation."""

from __future__ import annotations

import asyncio
import json

import httpx

TARGETS = {
    "aave-v3-pool": "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2",
    "aave-v2-pool": "0x7d2768dE32b0b80b7a3454c06BdAc94A69DDc7A9",
    "compound-cusdc": "0x39AA39c021df710E77FAC6A3A88B7a2d2d2c21e3",
}


async def main() -> None:
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for name, addr in TARGETS.items():
            r = await client.get(f"https://eth.blockscout.com/api/v2/smart-contracts/{addr}")
            if r.status_code != 200:
                print(f"{name}: status {r.status_code}")
                continue
            body = r.json()
            print(f"=== {name} ({addr}) ===")
            print("  name:", body.get("name"))
            print("  constructor_args:", str(body.get("constructor_args"))[:300])
            print("  decoded_constructor_args:", json.dumps(body.get("decoded_constructor_args"))[:500])
            cb = body.get("creation_bytecode") or ""
            print("  creation_bytecode len:", len(cb))
            print("  deployed_bytecode len:", len(body.get("deployed_bytecode") or ""))
            print()


if __name__ == "__main__":
    asyncio.run(main())
