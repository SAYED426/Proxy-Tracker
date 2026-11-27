"""Probe: explorer API capabilities + Safe proxy bytecode."""

from __future__ import annotations

import asyncio
import json

import httpx

from proxy_tracker.rpc import RpcClient

RPC = "https://ethereum-rpc.publicnode.com"
ES = "https://api.etherscan.io/v2/api"

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
SAFE = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"


async def main() -> None:
    async with httpx.AsyncClient(timeout=30) as client:
        print("=== Safe proxy bytecode ===")
        async with RpcClient([RPC], expected_chain_id=1) as rpc:
            code = await rpc.get_code(SAFE)
            print(code)

        print("\n=== Etherscan without API key: txlist ===")
        r = await client.get(
            ES,
            params={
                "chainid": "1",
                "module": "account",
                "action": "txlist",
                "address": POOL,
                "startblock": 0,
                "endblock": 99999999,
                "page": 1,
                "offset": 5,
                "sort": "asc",
            },
        )
        body = r.json()
        print("status:", body.get("status"), "| message:", str(body.get("message"))[:120])
        res = body.get("result")
        if isinstance(res, list):
            print(f"got {len(res)} txs")
            for t in res[:3]:
                print("  blk", t.get("blockNumber"), "to", t.get("to"), "hash", t.get("hash"))
        else:
            print("  result:", str(res)[:200])

        print("\n=== Etherscan without API key: contract creation ===")
        r = await client.get(
            ES,
            params={
                "chainid": "1",
                "module": "contract",
                "action": "getcontractcreation",
                "contractaddresses": POOL,
            },
        )
        body = r.json()
        print("status:", body.get("status"), "result:", str(body.get("result"))[:220])

        print("\n=== Blockscout (ethereum) ===")
        for base in ("https://eth.blockscout.com/api", "https://blockscout.com/api"):
            try:
                r = await client.get(
                    base,
                    params={"module": "account", "action": "txlist", "address": POOL, "page": 1},
                )
                body = r.json()
                ok = isinstance(body.get("result"), list)
                print(f"  {base}: status={body.get('status')} list={ok} n={len(body.get('result') or [])}")
            except Exception as exc:  # noqa: BLE001
                print(f"  {base}: ERROR {str(exc)[:100]}")

        print("\n=== Receipt probe for an upgrade tx (via RPC) ===")
        # Aave V3 Pool v3.0.1 upgrade - find it by scanning recent txs is slow;
        # instead check the receipt of a known tx hash from the txlist above.
        r = await client.get(
            ES,
            params={
                "chainid": "1",
                "module": "account",
                "action": "txlist",
                "address": POOL,
                "startblock": 0,
                "endblock": 99999999,
                "page": 1,
                "offset": 100,
                "sort": "asc",
            },
        )
        res = r.json().get("result")
        if isinstance(res, list):
            print(f"  total txs on page 1: {len(res)}")
            for t in res[:8]:
                print(
                    f"   blk={t.get('blockNumber'):>9} to={(t.get('to') or '-')[:12]} "
                    f"fn={t.get('functionName', '-')[:34]}"
                )


if __name__ == "__main__":
    asyncio.run(main())
