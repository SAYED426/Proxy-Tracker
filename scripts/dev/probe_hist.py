"""Probe: creation-tx fields + historical storage availability across RPCs."""

from __future__ import annotations

import asyncio
import json

import httpx

from proxy_tracker.rpc import RpcClient

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
DEPLOY_BLK = 16291127

ENDPOINTS = [
    "https://ethereum-rpc.publicnode.com",
    "https://eth.drpc.org",
    "https://eth-mainnet.public.blastapi.io",
    "https://gateway.tenderly.co/public/mainnet",
    "https://1rpc.io/eth",
    "https://rpc.flashbots.net",
    "https://eth.merkle.io",
    "https://rpc.mevblocker.io",
    "https://eth.rpc.blxrbdn.com",
    "https://virginia.rpc.blxrbdn.com",
]


async def check_historical(url: str) -> None:
    try:
        async with RpcClient([url], expected_chain_id=1, timeout=25, max_retries=1) as rpc:
            head = await rpc.block_number()
            try:
                slot = await rpc.get_storage_at(POOL, IMPL_SLOT, DEPLOY_BLK)
                code = await rpc.get_code(POOL, DEPLOY_BLK)
                print(
                    f"  {url:44} OK  slot@deploy={slot[-40:]}  code={len(code) - 2}b"
                )
            except Exception as exc:  # noqa: BLE001
                print(f"  {url:44} hist-ERR {str(exc)[:70]}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {url:44} unavailable ({type(exc).__name__})")


async def main() -> None:
    timeout = httpx.Timeout(45.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        print("=== full getcontractcreation payload ===")
        r = await client.get(
            "https://eth.blockscout.com/api",
            params={
                "module": "contract",
                "action": "getcontractcreation",
                "contractaddresses": POOL,
            },
        )
        print(json.dumps(r.json(), indent=2)[:1500])

        print("\n=== historical storage availability ===")
        await asyncio.gather(*(check_historical(u) for u in ENDPOINTS))


if __name__ == "__main__":
    asyncio.run(main())
