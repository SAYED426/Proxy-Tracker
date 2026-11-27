"""Probe: can we materialise verified source and get a storage layout from Foundry?"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile

import httpx

POOL_IMPL = "0xfcc00a1e250644d89af0df661bc6f04891e21585"
BS = "https://eth.blockscout.com"


async def main() -> None:
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        r = await client.get(f"{BS}/api/v2/smart-contracts/{POOL_IMPL}")
        body = r.json()
        print("name:", body.get("name"))
        print("compiler:", body.get("compiler_version"))
        print("evm_version:", body.get("evm_version"))
        print("optimization:", body.get("optimization_enabled"), body.get("optimization_runs"))
        src = body.get("source_code") or ""
        additional = body.get("additional_sources") or []
        print("source_code len:", len(src))
        print("additional_sources:", len(additional))
        for s in additional[:5]:
            print("   -", s.get("file_name"), len(s.get("source_code") or ""))

        # Materialise a project.
        tmp = tempfile.mkdtemp(prefix="pt-src-")
        print("\ntmp:", tmp)
        files = {}
        if src:
            files["src/Main.sol"] = src
        for s in additional:
            name = s.get("file_name") or ""
            if name:
                files[f"src/{name}"] = s.get("source_code") or ""

        for path, content in files.items():
            full = os.path.join(tmp, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as fh:
                fh.write(content)

        with open(os.path.join(tmp, "foundry.toml"), "w", encoding="utf-8") as fh:
            fh.write(
                '[profile.default]\n'
                'src = "src"\n'
                'out = "out"\n'
                'libs = []\n'
                'evm_version = "paris"\n'
                'optimizer = true\n'
                'optimizer_runs = 200\n'
            )

        env = dict(os.environ)
        env["PATH"] = os.path.expanduser("~/.foundry/bin") + ":" + env.get("PATH", "")

        print("\n--- forge build ---")
        proc = subprocess.run(
            ["forge", "build", "--root", tmp, "--offline"],
            capture_output=True, text=True, env=env, timeout=300,
        )
        print("exit:", proc.returncode)
        print((proc.stdout or "")[:2000])
        print((proc.stderr or "")[:3000])

        if proc.returncode == 0:
            print("\n--- forge inspect storage-layout ---")
            proc2 = subprocess.run(
                ["forge", "inspect", body.get("name") or "Pool", "storage-layout",
                 "--root", tmp, "--offline", "--json"],
                capture_output=True, text=True, env=env, timeout=300,
            )
            print("exit:", proc2.returncode)
            print((proc2.stdout or "")[:2500])
            print((proc2.stderr or "")[:1500])

        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
