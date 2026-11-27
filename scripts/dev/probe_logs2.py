"""Probe: raw Blockscout logs payload + true publicnode getLogs limit."""

from __future__ import annotations

import asyncio
import json

import httpx

from proxy_tracker.rpc import RpcClient

UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"
POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"


async def main() -> None:
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        print("=== raw Blockscout logs items ===")
        r = await client.get(
            f"https://eth.blockscout.com/api/v2/addresses/{POOL}/logs",
            params={"topic": UPGRADED},
        )
        body = r.json()
        items = body.get("items") or []
        print(f"items={len(items)}  next_page_params={json.dumps(body.get('next_page_params'))[:200]}")
        if items:
            print("--- first item ---")
            print(json.dumps(items[0], indent=2)[:2200])
            print("--- topic0 set across items ---")
            for it in items:
                dec = it.get("decoded")
                args = None
                if isinstance(dec, list) and dec:
                    args = (dec[0] or {}).get("args")
                print(
                    f"  blk={it.get('block_number')} ts={it.get('timestamp')} "
                    f"topics0={(it.get('topics') or [''])[0][:14]} args={str(args)[:70]}"
                )

        print("\n=== publicnode getLogs limit (descending) ===")
        async with RpcClient(
            ["https://ethereum-rpc.publicnode.com"], expected_chain_id=1, timeout=30, max_retries=1
        ) as rpc:
            head = await rpc.block_number()
            for size in (50_000, 20_000, 10_000, 5_000, 2_000, 1_000, 500, 100):
                start = max(0, head - size)
                try:
                    logs = await rpc.get_logs(
                        address=[POOL], topics=[UPGRADED, None], from_block=start, to_block=head
                    )
                    print(f"  range {size:>7}: OK ({len(logs)} logs)")
                except Exception as exc:  # noqa: BLE001
                    print(f"  range {size:>7}: {str(exc)[:80]}")


if __name__ == "__main__":
    asyncio.run(main())
