"""Probe: Blockscout endpoint availability per chain."""

from __future__ import annotations

import asyncio

import httpx

PROBES = [
    ("ethereum", "https://eth.blockscout.com", "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"),
    ("optimism", "https://optimism.blockscout.com", "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"),
    ("scroll", "https://scroll.blockscout.com", None),
    ("base", "https://base.blockscout.com", None),
    ("arbitrum", "https://arbitrum.blockscout.com", None),
    ("gnosis", "https://gnosis.blockscout.com", None),
    ("polygon", "https://polygon.blockscout.com", None),
    ("zksync", "https://zksync.blockscout.com", None),
    ("linea", "https://linea.blockscout.com", None),
    ("monad", "https://monad.blockscout.com", None),
    ("sei", "https://sei.blockscout.com", None),
    ("ink", "https://ink.blockscout.com", None),
]


async def probe(client: httpx.AsyncClient, name: str, base: str, addr: str | None) -> None:
    if not addr:
        return
    out = [f"{name:11} {base:38}"]
    try:
        r = await client.get(
            f"{base}/api",
            params={"module": "contract", "action": "getcontractcreation", "contractaddresses": addr},
        )
        body = r.json()
        res = body.get("result")
        blk = res[0].get("blockNumber") if isinstance(res, list) and res else None
        out.append(f"creation={'blk ' + str(blk) if blk else 'none'}")
    except Exception as exc:  # noqa: BLE001
        out.append(f"creation=ERR({type(exc).__name__})")

    try:
        r = await client.get(
            f"{base}/api",
            params={"module": "contract", "action": "getsourcecode", "address": addr},
        )
        body = r.json()
        res = body.get("result")
        out.append(f"source={'yes' if isinstance(res, list) and res and res[0].get('SourceCode') else 'no'}")
    except Exception as exc:  # noqa: BLE001
        out.append(f"source=ERR({type(exc).__name__})")

    try:
        r = await client.get(
            f"{base}/api/v2/addresses/{addr}/transactions",
            params={"filter": "to"},
        )
        body = r.json()
        items = body.get("items") or []
        out.append(f"txs={len(items)}")
    except Exception as exc:  # noqa: BLE001
        out.append(f"txs=ERR({type(exc).__name__})")

    print("  " + "  ".join(out))


async def main() -> None:
    timeout = httpx.Timeout(45.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for name, base, addr in PROBES:
            await probe(client, name, base, addr)


if __name__ == "__main__":
    asyncio.run(main())
