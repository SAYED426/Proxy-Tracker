"""Debug: show the real forge error for a failing layout."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile

import httpx

from proxy_tracker.layout import (
    _external_imports,
    _remappings_for_imports,
    _rewrite_remapping_targets,
    _run,
    build_source_bundle,
    materialise,
    merge_remappings,
)

logging.basicConfig(level=logging.DEBUG)
for noisy in ("httpx", "httpcore", "asyncio"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

BS = "https://eth.blockscout.com"
ADDR = "0x8147b99df7672a21809c9093e6f6ce1a60f119bd"


async def main() -> None:
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        r = await client.get(f"{BS}/api/v2/smart-contracts/{ADDR}")
        body = r.json()
        bundle = build_source_bundle(body)
        root = tempfile.mkdtemp(prefix="pt-dbg3-")
        materialise(bundle, root)

        imports = _external_imports(root)
        print("imports:", imports)
        installed = _remappings_for_imports(imports, root)
        print("installed:", installed)
        verifier = _rewrite_remapping_targets(bundle.remappings, root)
        merged = merge_remappings(verifier, installed)
        print("merged:")
        for m in merged:
            print("   ", m)
        materialise(bundle, root, merged)
        code, out, err = await _run(["forge", "build", "--root", root, "--quiet"], root, 300)
        print("build exit:", code)
        print((err or out)[:1800])
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
