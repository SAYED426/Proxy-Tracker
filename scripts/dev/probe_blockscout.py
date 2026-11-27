"""Probe: Blockscout API v2 capabilities (no API key needed)."""

from __future__ import annotations

import asyncio

import httpx

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"
BS = "https://eth.blockscout.com/api"


async def get(client: httpx.AsyncClient, url: str, **kw):
    try:
        r = await client.get(url, **kw)
        return r
    except Exception as exc:  # noqa: BLE001
        print(f"    !! {type(exc).__name__}: {str(exc)[:80]}")
        return None


async def main() -> None:
    timeout = httpx.Timeout(120.0, connect=15.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        print("=== v2: addresses/{addr}/logs with topic filter ===")
        r = await get(client, f"{BS}/v2/addresses/{POOL}/logs", params={"topic": UPGRADED})
        if r is not None:
            print("status:", r.status_code)
            try:
                body = r.json()
            except Exception:
                print(r.text[:200])
                body = {}
            items = body.get("items") or []
            print(f"items: {len(items)}  next_page_params: {str(body.get('next_page_params'))[:160]}")
            for it in items[:15]:
                decoded = (it.get("decoded") or [{}])
                args = decoded[0].get("args") if decoded else None
                print(
                    f"  blk={it.get('block_number')} tx={(it.get('tx_hash') or '')[:14]} "
                    f"decoded={str(args)[:90]}"
                )

        print("\n=== v2: smart-contracts/{addr} ===")
        r = await get(client, f"{BS}/v2/smart-contracts/{POOL}")
        if r is not None:
            print("status:", r.status_code)
            try:
                body = r.json()
            except Exception:
                print(r.text[:200])
                body = {}
            if isinstance(body, dict):
                print("  name:", body.get("name"), "| is_verified:", body.get("is_verified"))
                ct = body.get("creation_transaction") or {}
                print("  creation tx:", ct.get("hash"), "block:", ct.get("block_number"))
                print("  has abi:", bool(body.get("abi")), "| keys:", sorted(body.keys())[:22])

        print("\n=== legacy: contract/getcontractcreation ===")
        r = await get(client, f"{BS}", params={
            "module": "contract", "action": "getcontractcreation", "contractaddresses": POOL})
        if r is not None:
            print("status:", r.status_code, "| body:", str(r.json())[:200])

        print("\n=== legacy: contract/getsourcecode ===")
        r = await get(client, f"{BS}", params={
            "module": "contract", "action": "getsourcecode", "address": POOL})
        if r is not None:
            body = r.json()
            res = body.get("result")
            if isinstance(res, list) and res:
                e = res[0]
                print("  ContractName:", e.get("ContractName"), "| Compiler:", e.get("CompilerVersion"))
                print("  ABI len:", len(e.get("ABI") or ""), "| source:", bool(e.get("SourceCode")))
            else:
                print("  ", str(body)[:180])

        print("\n=== v2: transactions by address (filter to) ===")
        r = await get(client, f"{BS}/v2/addresses/{POOL}/transactions", params={"filter": "to"})
        if r is not None:
            body = r.json()
            items = body.get("items") or []
            print(f"status {r.status_code} items={len(items)}")
            for it in items[:5]:
                print(
                    f"  blk={it.get('block_number')} method={(it.get('method') or '-')[:30]} "
                    f"to={(it.get('to') or {}).get('hash')}"
                )

        print("\n=== other chain instances ===")
        for host in (
            "https://base.blockscout.com",
            "https://arbitrum.blockscout.com",
            "https://optimism.blockscout.com",
            "https://gnosis.blockscout.com",
            "https://polygon.blockscout.com",
            "https://scroll.blockscout.com",
            "https://linea.blockscout.com",
            "https://monad.blockscout.com",
        ):
            r = await get(client, f"{host}/api/v2/stats")
            if r is not None:
                print(f"  {host}: {r.status_code}")


if __name__ == "__main__":
    asyncio.run(main())
