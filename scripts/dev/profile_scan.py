"""Profile the scan path piece by piece."""

from __future__ import annotations

import asyncio
import logging
import time

from proxy_tracker.service import pool, scan_proxy

logging.basicConfig(level=logging.DEBUG)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

ADDR = "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"


async def main() -> None:
    t0 = time.monotonic()
    rpc = pool.get(1)
    await rpc.verify()
    print(f"verify: {time.monotonic() - t0:.2f}s")

    from proxy_tracker.service import _load_cached

    t0 = time.monotonic()
    cached = await _load_cached(1, ADDR.lower())
    print(f"_load_cached: {time.monotonic() - t0:.2f}s -> {cached is not None}")

    t0 = time.monotonic()
    report = await scan_proxy(1, ADDR, persist=True)
    print(f"scan_proxy (cached path): {time.monotonic() - t0:.2f}s -> {len(report.versions)} versions")

    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
