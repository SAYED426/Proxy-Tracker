"""Probe: server-side filtering - method filter and proxy-module eth_getLogs."""

from __future__ import annotations

import asyncio
import json

import httpx

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
BS = "https://eth.blockscout.com"
UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"


async def main() -> None:
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        print("=== Blockscout: transactions with method filter ===")
        for method in ("upgradeToAndCall", "upgradeTo", "upgrade"):
            r = await client.get(
                f"{BS}/api/v2/addresses/{POOL}/transactions",
                params={"filter": "to", "method": method},
            )
            try:
                body = r.json()
            except Exception:
                print(f"  method={method}: status {r.status_code} (non-json)")
                continue
            items = body.get("items") or []
            print(f"  method={method}: status={r.status_code} items={len(items)}")
            for it in items[:8]:
                print(
                    f"     blk={it.get('block_number')} ts={it.get('timestamp')} "
                    f"method={it.get('method')} hash={(it.get('hash') or '')[:16]}"
                )

        print("\n=== Blockscout: logs endpoint with topic (short timeout) ===")
        try:
            r = await client.get(
                f"{BS}/api/v2/addresses/{POOL}/logs", params={"topic": UPGRADED},
                timeout=30.0,
            )
            body = r.json()
            items = body.get("items") or []
            print(f"  status={r.status_code} items={len(items)}")
            for it in items[:10]:
                dec = (it.get("decoded") or [{}])
                print(f"     blk={it.get('block_number')} decoded={str(dec[0].get('args'))[:120]}")
        except Exception as exc:  # noqa: BLE001
            print(f"  FAILED {type(exc).__name__}: {str(exc)[:80]}")

        print("\n=== Etherscan proxy module: eth_getLogs (no key) ===")
        r = await client.get(
            "https://api.etherscan.io/v2/api",
            params={
                "chainid": "1",
                "module": "proxy",
                "action": "eth_getLogs",
                "address": POOL,
                "topic0": UPGRADED,
                "fromBlock": "0",
                "toBlock": "latest",
            },
        )
        print("  status:", r.status_code, "| body:", str(r.json())[:300])


if __name__ == "__main__":
    asyncio.run(main())
