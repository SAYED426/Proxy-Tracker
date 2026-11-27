"""Debug: admin slot value, proxy selectors, blockscout log tx field name."""

from __future__ import annotations

import asyncio
import json

import httpx

from proxy_tracker.detection import extract_selectors
from proxy_tracker.rpc import RpcClient

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
ADMIN_SLOT = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"


async def main() -> None:
    async with RpcClient(
        ["https://eth.drpc.org", "https://ethereum-rpc.publicnode.com"],
        expected_chain_id=1,
    ) as rpc:
        await rpc.verify()
        print("active rpc:", rpc.active_url)

        for slot in (IMPL_SLOT, ADMIN_SLOT):
            val = await rpc.get_storage_at(POOL, slot)
            print(f"slot {slot[:12]}... = {val}")

        code = await rpc.get_code(POOL)
        sels = sorted(extract_selectors(code))
        print("proxy selectors:", sels)

        impl = await rpc.get_storage_at(POOL, IMPL_SLOT)
        impl_addr = "0x" + impl[-40:]
        impl_code = await rpc.get_code(impl_addr)
        print("impl selectors:", sorted(extract_selectors(impl_code))[:40])

        print("\nproxy code contains admin slot const:",
              ADMIN_SLOT[2:] in code[2:].lower())

    print("\n=== blockscout log item keys ===")
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.get(
            "https://eth.blockscout.com/api/v2/addresses/0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2/logs",
            params={"topic": "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"},
        )
        items = r.json().get("items") or []
        if items:
            print("item keys:", sorted(items[0].keys()))
            print(json.dumps({k: v for k, v in items[0].items() if k != "address"}, indent=2)[:900])


if __name__ == "__main__":
    asyncio.run(main())
