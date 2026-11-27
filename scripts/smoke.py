"""Smoke test: detect a proxy and print its implementation history.

Usage:
    uv run python scripts/smoke.py <chain_id> <address> [--refresh]
"""

from __future__ import annotations

import asyncio
import sys

from proxy_tracker.chains import resolve_chain
from proxy_tracker.service import scan_proxy

# Well-known proxies with real upgrade history.
TARGETS = [
    # Aave V3 PoolAddressesProvider - UUPS, many upgrades
    (1, "0x794a61358D6845594F94dc1DB02A252b5b4814aD"),
    # Gnosis Safe proxy - non-upgradeable singleton
    (1, "0xd9Db270c1B5E3Bd161E8c8503c55cEABeE709552"),
    # Lido stETH? not a proxy. Use a Gnosis Safe instance
    (1, "0x41675C099F32369bf44B844c0022C5c3C3d0B5A9"),
]


async def main() -> int:
    args = sys.argv[1:]
    refresh = "--refresh" in args
    args = [a for a in args if not a.startswith("--")]

    if len(args) >= 2:
        chain_id, address = int(args[0]), args[1]
        targets = [(chain_id, address)]
    else:
        targets = TARGETS

    for cid, addr in targets:
        print("=" * 78)
        print(f"{resolve_chain(cid).name} :: {addr}")
        print("=" * 78)
        try:
            report = await scan_proxy(cid, addr, refresh=refresh, persist=False)
        except Exception as exc:  # noqa: BLE001
            print(f"  ERROR: {type(exc).__name__}: {exc}")
            continue

        p = report.proxy
        print(f"  kind              : {p.kind}  ({p.label})")
        print(f"  upgradeable       : {p.is_upgradeable}")
        print(f"  slot              : {p.slot}")
        print(f"  implementation    : {p.implementation}")
        print(f"  admin             : {p.admin}")
        print(f"  beacon            : {p.beacon}")
        print(f"  code size         : {p.code_size}")
        print(f"  history method    : {report.history.method}")
        print(f"  deployment block  : {report.history.deployment_block}")
        print(f"  upgrades found    : {report.history.upgrade_count}")
        print(f"  scanned range     : {report.history.scanned_from} -> {report.history.scanned_to}")
        print("  versions:")
        for v in report.versions:
            ts = f" ({v.block_timestamp})" if v.block_timestamp else ""
            flag = " <- current" if v.is_current else ""
            print(
                f"    {v.address}  blk={v.block_number}{ts}  "
                f"src={v.source}  ev={v.event or '-'}  tx={(v.tx_hash or '-')[:14]}{flag}"
            )
        for w in report.warnings:
            print(f"  ! {w}")
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
