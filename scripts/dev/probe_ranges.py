"""Probe: eth_getLogs block-range limits per free RPC endpoint."""

from __future__ import annotations

import asyncio
import time

from proxy_tracker.rpc import RpcClient

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"

ENDPOINTS = [
    "https://ethereum-rpc.publicnode.com",
    "https://eth.drpc.org",
    "https://1rpc.io/eth",
    "https://eth.merkle.io",
    "https://rpc.flashbots.net",
    "https://gateway.tenderly.co/public/mainnet",
    "https://eth-mainnet.public.blastapi.io",
    "https://rpc.payload.de",
    "https://api.securerpc.com/v1",
    "https://eth.llamarpc.com",
    "https://rpc.mevblocker.io",
]


async def probe(url: str) -> None:
    try:
        async with RpcClient([url], expected_chain_id=1, timeout=20, max_retries=1) as rpc:
            await rpc.verify()
            head = await rpc.block_number()
            best = 0
            for size in (100_000, 50_000, 10_000, 5_000, 2_000, 1_000, 500):
                start = max(0, head - size)
                try:
                    await rpc.get_logs(
                        address=[POOL], topics=[UPGRADED, None], from_block=start, to_block=head
                    )
                    best = size
                except Exception:
                    break
            print(f"  {url:44} head={head}  max_range={best}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {url:44} UNAVAILABLE ({type(exc).__name__}: {str(exc)[:50]})")


async def main() -> None:
    results = await asyncio.gather(*(probe(u) for u in ENDPOINTS))
    print("\nDone.")


if __name__ == "__main__":
    asyncio.run(main())
