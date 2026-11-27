"""Debug: why do eth_calls revert? Test gas limits, sanity contract, cast comparison."""

from __future__ import annotations

import asyncio

import httpx

from proxy_tracker import slots as S

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"
WETH = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"

CALLS = [
    ("aave-implementation()", POOL, S.SEL_IMPLEMENTATION),
    ("aave-admin()", POOL, S.SEL_ADMIN),
    ("weth-decimals()", WETH, "0x313ce567"),
    ("weth-name()", WETH, "0x06fdde03"),
]

PAYLOADS = [
    ("no gas", {}),
    ("gas=30M", {"gas": hex(30_000_000)}),
    ("gas=100M", {"gas": hex(100_000_000)}),
    ("from=0x0", {"from": "0x" + "0" * 40}),
]


async def main() -> None:
    async with httpx.AsyncClient(timeout=45) as client:
        for name, to, data in CALLS:
            for label, extra in PAYLOADS:
                payload = {"to": to, "data": data, **extra}
                body = {"jsonrpc": "2.0", "id": 1, "method": "eth_call", "params": [payload, "latest"]}
                try:
                    r = await client.post("https://eth.drpc.org", json=body)
                    j = r.json()
                    result = j.get("result")
                    error = j.get("error")
                    desc = f"result={result}" if result else f"error={str(error)[:80]}"
                except Exception as exc:  # noqa: BLE001
                    desc = f"EXC {type(exc).__name__}"
                print(f"  {name:22} {label:9} -> {desc}")
            print()


if __name__ == "__main__":
    asyncio.run(main())
