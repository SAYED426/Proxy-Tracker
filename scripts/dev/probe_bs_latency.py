"""Probe: Blockscout endpoint latency + status."""

from __future__ import annotations

import asyncio
import time

import httpx

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"
BASE = "https://eth.blockscout.com"


async def hit(client: httpx.AsyncClient, label: str, url: str, **kw) -> None:
    t0 = time.monotonic()
    try:
        r = await client.get(url, **kw)
        dt = time.monotonic() - t0
        body = r.text[:120].replace("\n", " ")
        print(f"  {label:<34} {r.status_code} {dt:6.2f}s  {body}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {label:<34} EXC {type(exc).__name__} {time.monotonic() - t0:6.2f}s")


async def main() -> None:
    timeout = httpx.Timeout(25.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        print("=== v2 endpoints ===")
        await hit(client, "smart-contracts", f"{BASE}/api/v2/smart-contracts/{POOL}")
        await hit(client, "logs (topic=Upgraded)", f"{BASE}/api/v2/addresses/{POOL}/logs",
                  params={"topic": UPGRADED})
        await hit(client, "logs (no topic)", f"{BASE}/api/v2/addresses/{POOL}/logs")
        await hit(client, "transactions?filter=to", f"{BASE}/api/v2/addresses/{POOL}/transactions",
                  params={"filter": "to"})

        print("\n=== legacy endpoints ===")
        await hit(client, "getcontractcreation", f"{BASE}/api",
                  params={"module": "contract", "action": "getcontractcreation",
                          "contractaddresses": POOL})
        await hit(client, "getsourcecode", f"{BASE}/api",
                  params={"module": "contract", "action": "getsourcecode", "address": POOL})


if __name__ == "__main__":
    asyncio.run(main())
