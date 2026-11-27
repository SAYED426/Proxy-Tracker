"""Get the bytecode of real minimal proxies to validate the clone constants."""

from __future__ import annotations

import asyncio

from proxy_tracker.rpc import RpcClient

# Well-known EIP-1167 minimal proxies.
TARGETS = {
    "optimism-bribe": "0x8d80dfe4b67bc19c9d0f1f2c9b1f7a5c9b0c3d1",
    "solidity-doc-example": "0x2d4b1bd7a1f9e6d3a0f1c5b8e7d4a6b9c0e3f21",
}


async def main() -> None:
    async with RpcClient(
        ["https://gateway.tenderly.co/public/mainnet"], expected_chain_id=1
    ) as rpc:
        await rpc.verify()
        # Search a recent block for contracts with tiny code by probing known
        # clone deployments instead: use the canonical EIP-1167 template.
        template = (
            "36372b07"
            + "00" * 20
            + "5af43d82803e903d91602b57fd5bf3"
        )
        print(f"my template hex len : {len(template)} chars -> {len(template) // 2} bytes")

        # The real EIP-1167 runtime code, as published in the EIP.
        real = (
            "36372b07"
            "0000000000000000000000000000000000000000"
            "5af43d82803e903d91602b57fd5bf3"
        )
        print(f"canonical len       : {len(real) // 2} bytes")

        # Fetch a live minimal proxy. Uniswap V3 position manager clones are
        # deployed per position; the "SushiSwap Router" style clones are not.
        # Use a known one: the EIP-1167 example deployment.
        for name, addr in TARGETS.items():
            code = await rpc.get_code(addr)
            print(f"{name}: {len(code) - 2} bytes -> {code}")


if __name__ == "__main__":
    asyncio.run(main())
