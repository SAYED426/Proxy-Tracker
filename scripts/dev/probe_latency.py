"""Probe: per-endpoint latency for the calls the scan actually makes."""

from __future__ import annotations

import asyncio
import time

import httpx

URLS = [
    "https://gateway.tenderly.co/public/mainnet",
    "https://eth.drpc.org",
    "https://eth-mainnet.public.blastapi.io",
    "https://rpc.mevblocker.io",
    "https://ethereum-rpc.publicnode.com",
    "https://eth.merkle.io",
]

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
IMPL_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
UPGRADED = "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"


async def timed(client: httpx.AsyncClient, url: str, method: str, params: list) -> tuple[str, float]:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    t0 = time.monotonic()
    try:
        r = await client.post(url, json=body)
        dt = time.monotonic() - t0
        j = r.json()
        if "error" in j:
            return f"ERR {str(j['error'].get('message'))[:40]}", dt
        return "ok", dt
    except Exception as exc:  # noqa: BLE001
        return f"EXC {type(exc).__name__}", time.monotonic() - t0


async def main() -> None:
    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for url in URLS:
            print(f"\n{url}")
            for label, method, params in [
                ("chainId     ", "eth_chainId", []),
                ("blockNumber ", "eth_blockNumber", []),
                ("getCode     ", "eth_getCode", [POOL, "latest"]),
                ("storage@old ", "eth_getStorageAt", [POOL, IMPL_SLOT, hex(16291127)]),
                ("getLogs500k ", "eth_getLogs", [
                    {"fromBlock": hex(20000000), "toBlock": hex(20500000),
                     "address": [POOL], "topics": [UPGRADED, None]}]),
            ]:
                status, dt = await timed(client, url, method, params)
                print(f"  {label} {status:<48} {dt:6.2f}s")


if __name__ == "__main__":
    asyncio.run(main())
