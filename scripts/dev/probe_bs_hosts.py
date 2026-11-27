"""Probe: which Blockscout instances serve the endpoints we actually use?"""

from __future__ import annotations

import asyncio

import httpx

HOSTS = [
    "https://eth.blockscout.com",
    "https://optimism.blockscout.com",
    "https://base.blockscout.com",
    "https://arbitrum.blockscout.com",
    "https://polygon.blockscout.com",
    "https://gnosis.blockscout.com",
    "https://scroll.blockscout.com",
    "https://bsc.blockscout.com",
    "https://zksync.blockscout.com",
    "https://linea.blockscout.com",
]

ADDR = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"


async def hit(client: httpx.AsyncClient, label: str, url: str, **kw):
    try:
        r = await client.get(url, timeout=25.0, **kw)
        try:
            body = r.json()
            keys = ",".join(sorted(body.keys())[:6]) if isinstance(body, dict) else ""
        except ValueError:
            keys = "(not json)"
        return f"{r.status_code} {keys}"
    except Exception as exc:  # noqa: BLE001
        return f"EXC {type(exc).__name__}"


async def main() -> None:
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for host in HOSTS:
            a = await hit(client, "v2-sc", f"{host}/api/v2/smart-contracts/{ADDR}")
            b = await hit(client, "v2-tx", f"{host}/api/v2/addresses/{ADDR}/transactions",
                          params={"filter": "to"})
            c = await hit(client, "legacy", f"{host}/api",
                          params={"module": "contract", "action": "getcontractcreation",
                                  "contractaddresses": ADDR})
            print(f"{host:38} v2-sc={a:28} v2-tx={b:28} legacy={c}")


if __name__ == "__main__":
    asyncio.run(main())
