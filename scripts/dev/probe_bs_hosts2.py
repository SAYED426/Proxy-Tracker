"""Probe: Blockscout hosts, tested with an address that exists on each chain."""

from __future__ import annotations

import asyncio

import httpx

# Aave V3 PoolAddressesProvider - deployed on all of these chains.
A3 = "0x794a61358D6845594F94dc1DB02A252b5b4814aD"

HOSTS = [
    ("ethereum", "https://eth.blockscout.com", A3),
    ("base", "https://base.blockscout.com", A3),
    ("arbitrum", "https://arbitrum.blockscout.com", A3),
    ("polygon", "https://polygon.blockscout.com", A3),
    ("gnosis", "https://gnosis.blockscout.com", A3),
    ("optimism", "https://optimism.blockscout.com", A3),
    ("scroll", "https://scroll.blockscout.com", A3),
    ("zksync", "https://zksync.blockscout.com", A3),
    ("bsc", "https://bsc.blockscout.com", A3),
    ("linea", "https://linea.blockscout.com", A3),
    ("monad", "https://monad.blockscout.com", A3),
    ("ink", "https://ink.blockscout.com", A3),
]


async def get(client: httpx.AsyncClient, url: str, **kw) -> tuple[int, str]:
    try:
        r = await client.get(url, timeout=25.0, **kw)
        try:
            body = r.json()
            if isinstance(body, dict):
                if "items" in body:
                    return r.status_code, f"items={len(body['items'])}"
                if "abi" in body:
                    return r.status_code, f"abi={len(body['abi'] or [])} name={body.get('name')}"
                if "result" in body:
                    return r.status_code, f"legacy result"
                return r.status_code, str(body)[:60]
        except ValueError:
            pass
        return r.status_code, "(not json)"
    except Exception as exc:  # noqa: BLE001
        return 0, f"EXC {type(exc).__name__}"


async def main() -> None:
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for name, host, addr in HOSTS:
            sc, sc_info = await get(client, f"{host}/api/v2/smart-contracts/{addr}")
            tx, tx_info = await get(client, f"{host}/api/v2/addresses/{addr}/transactions",
                                    params={"filter": "to"})
            legacy, legacy_info = await get(
                client, f"{host}/api",
                params={"module": "contract", "action": "getcontractcreation",
                        "contractaddresses": addr})
            usable = "YES" if (sc == 200 or legacy == 200) else "no "
            print(f"{usable} {name:10} v2-sc={sc} {sc_info[:34]:36} v2-tx={tx} {tx_info[:22]:24} legacy={legacy} {legacy_info[:20]}")


if __name__ == "__main__":
    asyncio.run(main())
