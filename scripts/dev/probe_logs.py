"""Probe: Blockscout logs endpoint viability + publicnode getLogs limits (retested)."""

from __future__ import annotations

import asyncio
import time

import httpx

from proxy_tracker.rpc import RpcClient

UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"

CASES = [
    ("ethereum/aave-v3-pool", "https://eth.blockscout.com", "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"),
    ("arbitrum/aave-v3-pap", "https://arbitrum.blockscout.com", "0x794a61358D6845594F94dc1DB02A252b5b4814aD"),
    ("base/aave-v3-pap", "https://base.blockscout.com", "0x794a61358D6845594F94dc1DB02A252b5b4814aD"),
    ("optimism/aave-v3-pap", "https://optimism.blockscout.com", "0x794a61358D6845594F94dc1DB02A252b5b4814aD"),
    ("ethereum/compound-cusdc", "https://eth.blockscout.com", "0x39AA39c021df710E77FAC6A3A88B7a2d2d2c21e3"),
]


async def probe_logs(client: httpx.AsyncClient, label: str, base: str, addr: str) -> None:
    t0 = time.time()
    try:
        r = await client.get(
            f"{base}/api/v2/addresses/{addr}/logs",
            params={"topic": UPGRADED},
            timeout=180.0,
        )
        body = r.json()
        items = body.get("items") or []
        print(f"  {label:26} status={r.status_code} items={len(items)} in {time.time() - t0:5.1f}s")
        for it in items[:6]:
            dec = (it.get("decoded") or [{}])
            args = dec[0].get("args") if dec else None
            print(f"       blk={it.get('block_number')} args={str(args)[:100]}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {label:26} FAILED {type(exc).__name__} after {time.time() - t0:5.1f}s")


async def probe_rpc_limits() -> None:
    url = "https://ethereum-rpc.publicnode.com"
    for attempt in range(2):
        try:
            async with RpcClient([url], expected_chain_id=1, timeout=30, max_retries=1) as rpc:
                head = await rpc.block_number()
                for size in (100_000, 20_000, 10_000, 5_000, 2_000, 1_000):
                    start = max(0, head - size)
                    try:
                        await rpc.get_logs(
                            address=["0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"],
                            topics=[UPGRADED, None],
                            from_block=start,
                            to_block=head,
                        )
                        print(f"  attempt {attempt}: range {size} OK")
                    except Exception as exc:  # noqa: BLE001
                        print(f"  attempt {attempt}: range {size} -> {str(exc)[:90]}")
                        break
        except Exception as exc:  # noqa: BLE001
            print(f"  attempt {attempt}: RPC unavailable: {str(exc)[:90]}")
        await asyncio.sleep(2)


async def main() -> None:
    timeout = httpx.Timeout(180.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        print("=== Blockscout v2 logs (topic=Upgraded) ===")
        await asyncio.gather(*(probe_logs(client, *c) for c in CASES))

        print("\n=== publicnode getLogs limits (retest) ===")
        await probe_rpc_limits()


if __name__ == "__main__":
    asyncio.run(main())
