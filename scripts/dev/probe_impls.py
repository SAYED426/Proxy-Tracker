"""Probe: Blockscout v2 smart-contract implementations history field."""

from __future__ import annotations

import asyncio
import json

import httpx

TARGETS = {
    "AaveV3Pool": "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2",
    "AaveV2LendingPool": "0x7d2768dE32b0b80b7a3454c06BdAc94A69DDc7A9",
}


async def main() -> None:
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for name, addr in TARGETS.items():
            print(f"=== {name} ===")
            r = await client.get(f"https://eth.blockscout.com/api/v2/smart-contracts/{addr}")
            body = r.json()
            impls = body.get("implementations")
            print("  implementations type:", type(impls).__name__)
            print("  implementations:", json.dumps(impls)[:900])
            print("  conflicting:", json.dumps(body.get("conflicting_implementations"))[:300])
            print("  is_verified:", body.get("is_verified"), "| name:", body.get("name"))
            print()

        print("=== tx list method names (AaveV3Pool, filter=to, page 1) ===")
        r = await client.get(
            "https://eth.blockscout.com/api/v2/addresses/0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2/transactions",
            params={"filter": "to"},
        )
        body = r.json()
        methods = {}
        for it in body.get("items") or []:
            m = it.get("method")
            methods[m] = methods.get(m, 0) + 1
        print("  methods on page 1:", json.dumps(methods, indent=2)[:900])
        print("  next_page_params:", json.dumps(body.get("next_page_params"))[:200])


if __name__ == "__main__":
    asyncio.run(main())
