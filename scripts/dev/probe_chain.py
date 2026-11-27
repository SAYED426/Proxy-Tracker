"""Probe: which candidate addresses are real proxies, and how does getLogs behave?"""

from __future__ import annotations

import asyncio
import time

from proxy_tracker.rpc import RpcClient

RPC = "https://ethereum-rpc.publicnode.com"

CANDIDATES = {
    "AaveV3Pool": "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2",
    "AaveV2LendingPool": "0x7d2768dE32b0b80b7a3454c06BdAc94A69DDc7A9",
    "AaveV3PoolAddressesProvider": "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
    "CompoundV2cDAI": "0x5d3a536E4D6DbD6114cc1Ead35777bAB948E3643",
    "Safe_vitalik": "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045",
    "SafeSingleton1.4.1": "0x29fcb43b46531bc7c3bb0e66b2a3e445e692c9b",
    "GnosisSafeSingleton1.3.0": "0xd9Db270c1B5E3Bd161E8c8503c55cEABeE709552",
    "Lido_stETH": "0xae7ab96520DE3A18E5e111B5EaAb095312D7fE84",
    "UniswapV3NFTManager": "0xC36442b4a4522E871399CD717aBDD847Ab11FE88",
    "SushiSwapRouter": "0xd9e86c45F3E7e8F8C2b3a4F5D5E5a9c9c0d8e7f6",
}

UPGRADED_TOPIC = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"
IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"


async def main() -> None:
    async with RpcClient([RPC], expected_chain_id=1, timeout=45) as rpc:
        await rpc.verify()
        head = await rpc.block_number()
        print(f"head = {head}\n")

        print("--- code sizes ---")
        for name, addr in CANDIDATES.items():
            try:
                code = await rpc.get_code(addr)
                slot = await rpc.get_storage_at(addr, IMPL_SLOT)
                impl = "0x" + slot[2:].lower()[-40:]
                has_impl = impl != "0x" + "0" * 40
                print(
                    f"{name:32} size={len(code) - 2:>7}  impl_slot={'YES ' + impl if has_impl else 'no'}"
                )
            except Exception as exc:  # noqa: BLE001
                print(f"{name:32} ERROR {exc}")

        print("\n--- getLogs range tolerance (AaveV3Pool) ---")
        target = CANDIDATES["AaveV3Pool"]
        for size in (head, 1_000_000, 100_000, 10_000, 1_000):
            start = max(0, head - size)
            t0 = time.time()
            try:
                logs = await rpc.get_logs(
                    address=[target], topics=[UPGRADED_TOPIC, None], from_block=start, to_block=head
                )
                dt = time.time() - t0
                print(f"  range {size:>10} blocks -> {len(logs):>3} logs in {dt:6.2f}s")
                if logs:
                    print(f"    first: blk={int(logs[0]['blockNumber'], 16)} last: blk={int(logs[-1]['blockNumber'], 16)}")
                    break
            except Exception as exc:  # noqa: BLE001
                print(f"  range {size:>10} blocks -> FAILED after {time.time() - t0:5.2f}s: {str(exc)[:110]}")

        print("\n--- historical state availability ---")
        for blk in (1, 15_000_000, 20_000_000):
            try:
                code = await rpc.get_code(target, blk)
                slot = await rpc.get_storage_at(target, IMPL_SLOT, blk)
                print(f"  blk {blk:>10}: code={len(code) - 2} bytes, slot={slot[:14]}...")
            except Exception as exc:  # noqa: BLE001
                print(f"  blk {blk:>10}: ERROR {str(exc)[:90]}")


if __name__ == "__main__":
    asyncio.run(main())
