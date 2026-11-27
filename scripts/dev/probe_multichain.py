"""Multi-chain and edge-case validation."""

from __future__ import annotations

import asyncio

from proxy_tracker.service import scan_proxy

# The same Aave V3 PoolAddressesProvider address on several chains.
A3 = "0x794a61358D6845594F94dc1DB02A252b5b4814aD"

CASES = [
    (1, "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2", "Aave V3 Pool (ethereum)"),
    (42161, A3, "Aave V3 PoolAddressesProvider (arbitrum)"),
    (8453, A3, "Aave V3 PoolAddressesProvider (base)"),
    (10, A3, "Aave V3 PoolAddressesProvider (optimism)"),
    (137, A3, "Aave V3 PoolAddressesProvider (polygon)"),
    (1, "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", "USDC (not a proxy)"),
    (1, "0x000000000000000000000000000000000000dEaD", "burn address (no code)"),
]


async def main() -> None:
    for chain_id, address, label in CASES:
        print(f"=== {label} ===")
        try:
            report = await scan_proxy(chain_id, address, persist=False)
        except Exception as exc:  # noqa: BLE001
            print(f"  ERROR {type(exc).__name__}: {exc}")
            print()
            continue

        p = report.proxy
        h = report.history
        print(f"  kind          : {p.kind} ({p.label})")
        print(f"  upgradeable   : {p.is_upgradeable}")
        print(f"  implementation : {p.implementation}")
        print(f"  admin         : {p.admin}")
        print(f"  engine        : {h.method}")
        print(f"  deployment    : {h.deployment_block}")
        print(f"  versions      : {len(h.versions)}  (upgrades: {h.upgrade_count})")
        for v in h.versions[:6]:
            flag = " <- current" if v.is_current else ""
            print(f"     {v.address}  blk={v.block_number}{flag}")
        if len(h.versions) > 6:
            print(f"     ... and {len(h.versions) - 6} more")
        for w in report.warnings[:2]:
            print(f"  ! {w[:120]}")
        print()


if __name__ == "__main__":
    asyncio.run(main())
