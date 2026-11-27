"""Debug: accessor calls on Aave proxy + drpc getLogs range limit."""

from __future__ import annotations

import asyncio

from proxy_tracker import slots as S
from proxy_tracker.rpc import RpcClient

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"


async def check_accessors() -> None:
    print("=== accessor eth_calls on the Aave proxy ===")
    calls = [
        ("implementation()", S.SEL_IMPLEMENTATION),
        ("admin()", S.SEL_ADMIN),
        ("proxyType()", S.SEL_PROXY_TYPE),
        ("upgradeToAndCall", S.SEL_UPGRADE_TO_AND_CALL),
        ("changeAdmin(address)", S.SEL_CHANGE_ADMIN),
        ("proxiableUUID()", S.SEL_INTERFACE_ID),
    ]
    async with RpcClient(["https://eth.drpc.org"], expected_chain_id=1) as rpc:
        for name, sel in calls:
            try:
                res = await rpc.call("eth_call", [{"to": POOL, "data": sel}, "latest"])
                print(f"  {name:24} -> {res}")
            except Exception as exc:  # noqa: BLE001
                print(f"  {name:24} -> ERROR {str(exc)[:70]}")


async def check_ranges(url: str) -> None:
    print(f"\n=== getLogs range limit: {url} ===")
    async with RpcClient([url], expected_chain_id=1, timeout=40, max_retries=1) as rpc:
        try:
            head = await rpc.block_number()
        except Exception as exc:  # noqa: BLE001
            print("  unavailable:", str(exc)[:70])
            return
        for size in (500_000, 200_000, 100_000, 50_000, 20_000, 10_000, 5_000, 1_000):
            start = max(0, head - size)
            t0 = asyncio.get_event_loop().time()
            try:
                logs = await rpc.get_logs(
                    address=[POOL], topics=[UPGRADED, None], from_block=start, to_block=head
                )
                dt = asyncio.get_event_loop().time() - t0
                print(f"  range {size:>7}: OK ({len(logs)} logs, {dt:.2f}s)")
            except Exception as exc:  # noqa: BLE001
                print(f"  range {size:>7}: {str(exc)[:70]}")


async def main() -> None:
    await check_accessors()
    for url in (
        "https://eth.drpc.org",
        "https://gateway.tenderly.co/public/mainnet",
        "https://eth-mainnet.public.blastapi.io",
        "https://rpc.mevblocker.io",
    ):
        await check_ranges(url)


if __name__ == "__main__":
    asyncio.run(main())
