"""Debug: trace the dependency resolution path."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile

import httpx

from proxy_tracker.layout import (
    _install_package,
    _package_for,
    _unresolved_imports,
    build_source_bundle,
    materialise,
    merge_remappings,
    _run,
)

logging.basicConfig(level=logging.DEBUG)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

BS = "https://eth.blockscout.com"
ADDR = "0x728a138a4823392c2efa55e028d434f526fe03cf"


async def main() -> None:
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        r = await client.get(f"{BS}/api/v2/smart-contracts/{ADDR}")
        body = r.json()
        bundle = build_source_bundle(body)
        print("verifier remappings:", bundle.remappings)

        root = tempfile.mkdtemp(prefix="pt-dep-")
        materialise(bundle, root)
        code, out, err = await _run(["forge", "build", "--root", root, "--quiet"], root, 300)
        print("build 1 exit:", code)
        output = f"{out}\n{err}"
        imports = _unresolved_imports(output)
        print("unresolved imports:", imports[:12])
        for imp in imports[:12]:
            print(f"   {imp}  -> package {_package_for(imp)}")

        installed = {}
        for imp in imports:
            pkg = _package_for(imp)
            if pkg and pkg not in installed:
                remap = _install_package(pkg, root)
                print(f"   install {pkg}: {remap}")
                if remap:
                    installed[pkg] = remap

        merged = merge_remappings(bundle.remappings, installed)
        print("merged remappings:", merged)
        materialise(bundle, root, merged)
        code, out, err = await _run(["forge", "build", "--root", root, "--quiet"], root, 300)
        print("build 2 exit:", code)
        print((err or out)[:2500])
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
