"""Debug: why do some layouts fail to build?"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile

import httpx

from proxy_tracker.layout import build_source_bundle, materialise

BS = "https://eth.blockscout.com"
ADDR = "0x728a138a4823392c2efa55e028d434f526fe03cf"


async def main() -> None:
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        r = await client.get(f"{BS}/api/v2/smart-contracts/{ADDR}")
        body = r.json()
        print("name:", body.get("name"), "| compiler:", body.get("compiler_version"))
        print("evm:", body.get("evm_version"), "| opt:", body.get("optimization_enabled"))
        bundle = build_source_bundle(body)
        print("files:", len(bundle.files))
        for p in sorted(bundle.files)[:6]:
            print("   ", p)

        root = tempfile.mkdtemp(prefix="pt-dbg-")
        materialise(bundle, root)

        env = dict(os.environ)
        env["PATH"] = os.path.expanduser("~/.foundry/bin") + ":" + env.get("PATH", "")

        proc = await asyncio.create_subprocess_exec(
            "forge", "build", "--root", root,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=300)
        print("\nexit:", proc.returncode)
        print("stdout:", out.decode()[:1500])
        print("stderr:", err.decode()[:4000])
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
