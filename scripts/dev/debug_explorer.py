"""Debug: exercise the explorer resolver in isolation."""

from __future__ import annotations

import asyncio
import logging

from proxy_tracker.explorer import BlockscoutExplorer, resolver

logging.basicConfig(level=logging.DEBUG)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

POOL = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"


async def main() -> None:
    print("=== raw Blockscout calls ===")
    bs = BlockscoutExplorer("https://eth.blockscout.com")
    creation = await bs.get_creation(POOL)
    print("  creation:", creation)
    ctor = await bs._constructor_args(POOL)
    print("  constructor args:", ctor)
    contract = await bs.get_contract(POOL)
    print("  contract name:", contract.name if contract else None)
    if contract:
        print("  admin arg:", contract.constructor_address_arg("admin"))

    print("\n=== via resolver ===")
    print("  creation:", await resolver.get_creation(1, POOL))
    c, backend = await resolver.get_contract(1, POOL)
    print("  contract:", c.name if c else None, "backend:", backend)
    if c:
        print("  admin arg:", c.constructor_address_arg("admin"))
    await resolver.close()


if __name__ == "__main__":
    asyncio.run(main())
