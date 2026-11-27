"""Debug: remaining build failures - show the first unresolved imports."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile

import httpx

from proxy_tracker.layout import (
    _external_imports,
    _install_package,
    _package_for,
    _run,
    build_source_bundle,
    materialise,
    merge_remappings,
)

BS = "https://eth.blockscout.com"


async def main() -> None:
    addrs = sys.argv[1:] or ["0x34339f94350ec5274ea44d0c37dae9e968c44081"]
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        for addr in addrs:
            r = await client.get(f"{BS}/api/v2/smart-contracts/{addr}")
            body = r.json()
            bundle = build_source_bundle(body)
            root = tempfile.mkdtemp(prefix="pt-dbg2-")
            materialise(bundle, root)
            imports = _external_imports(root)
            external = [i for i in imports if _package_for(i) is None]
            print(f"=== {addr} ({body.get('name')}) ===")
            print(f"  total imports: {len(imports)}, unknown packages: {len(external)}")
            for imp in sorted(set(external))[:8]:
                print("    ", imp)
            installed = {
                p: r
                for p, i in ((_package_for(i), i) for i in imports)
                if p and (r := _install_package(p, root))
            }
            if installed:
                materialise(bundle, root, merge_remappings(bundle.remappings, installed))
                code, out, err = await _run(["forge", "build", "--root", root, "--quiet"], root, 300)
                print("  build exit:", code)
                if code != 0:
                    text = (err or out)
                    for line in text.splitlines()[:8]:
                        print("     ", line[:170])
            shutil.rmtree(root, ignore_errors=True)
            print()


if __name__ == "__main__":
    asyncio.run(main())
