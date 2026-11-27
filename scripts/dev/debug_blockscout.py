"""Debug: Blockscout v2 payload fields + legacy API status."""

from __future__ import annotations

import asyncio
import json

import httpx

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"


async def main() -> None:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        print("=== legacy getcontractcreation ===")
        r = await client.get(
            "https://eth.blockscout.com/api",
            params={"module": "contract", "action": "getcontractcreation", "contractaddresses": POOL},
        )
        print("  status:", r.status_code)
        print("  body:", r.text[:300])

        print("\n=== legacy getsourcecode ===")
        r = await client.get(
            "https://eth.blockscout.com/api",
            params={"module": "contract", "action": "getsourcecode", "address": POOL},
        )
        print("  status:", r.status_code, "| body:", r.text[:200])

        print("\n=== v2 smart-contracts ===")
        r = await client.get(f"https://eth.blockscout.com/api/v2/smart-contracts/{POOL}")
        body = r.json()
        print("  status:", r.status_code)
        print("  keys:", sorted(body.keys()))
        for key in ("name", "is_verified", "is_fully_verified", "compiler_version", "is_proxy", "proxy_type"):
            print(f"  {key}: {body.get(key)}")
        ct = body.get("creation_transaction")
        print("  creation_transaction:", json.dumps(ct)[:300])
        abi = body.get("abi")
        print("  abi entries:", len(abi) if isinstance(abi, list) else type(abi).__name__)
        print("  additional_sources:", type(body.get("additional_sources")).__name__)

        print("\n=== v2 transactions filtered to, look for the creation ===")
        r = await client.get(
            f"https://eth.blockscout.com/api/v2/addresses/{POOL}/internal-transactions",
            params={"filter": "to"},
        )
        print("  internal-tx status:", r.status_code)
        if r.status_code == 200:
            body = r.json()
            items = body.get("items") or []
            print("  items:", len(items))
            for it in items[:5]:
                print("   ", json.dumps(it)[:220])

        print("\n=== v2: search for creation via address's tx list (oldest pages) ===")
        # Walk to the oldest page to find the deployment tx.
        params = {"filter": "to"}
        pages = 0
        while pages < 60:
            r = await client.get(
                f"https://eth.blockscout.com/api/v2/addresses/{POOL}/transactions", params=params
            )
            body = r.json()
            items = body.get("items") or []
            if not items:
                break
            oldest = min(
                (i.get("block_number") or 0 for i in items),
                default=0,
            )
            nxt = body.get("next_page_params")
            if not nxt:
                print(f"  last page: {len(items)} items, oldest blk {oldest}")
                for i in items[-3:]:
                    print("   ", i.get("block_number"), i.get("method"), (i.get("hash") or "")[:14])
                break
            params = {**nxt}
            pages += 1
        print("  pages walked:", pages)


if __name__ == "__main__":
    asyncio.run(main())
