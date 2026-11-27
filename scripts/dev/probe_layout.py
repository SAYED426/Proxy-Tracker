"""Probe: end-to-end storage layout extraction for two Aave Pool versions."""

from __future__ import annotations

import asyncio
import time

import httpx

from proxy_tracker.layout import build_source_bundle, diff_layouts, fetch_storage_layout

BS = "https://eth.blockscout.com"
BEFORE = "0xfcc00a1e250644d89af0df661bc6f04891e21585"
AFTER = "0xf1cd4193bbc1ad4a23e833170f49d60f3d35a621"


async def main() -> None:
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        payloads = {}
        for label, addr in (("before", BEFORE), ("after", AFTER)):
            r = await client.get(f"{BS}/api/v2/smart-contracts/{addr}")
            body = r.json()
            body["address"] = addr
            payloads[label] = body
            bundle = build_source_bundle(body)
            print(f"{label}: {body.get('name')}  files={len(bundle.files)}  "
                  f"compiler={bundle.compiler_version} evm={bundle.evm_version}")

        layouts = {}
        for label, body in payloads.items():
            t0 = time.monotonic()
            lay = await fetch_storage_layout(body, body["address"])
            dt = time.monotonic() - t0
            if lay is None:
                print(f"{label}: layout UNAVAILABLE ({dt:.1f}s)")
            else:
                layouts[label] = lay
                print(f"{label}: {len(lay.variables)} variables ({dt:.1f}s)")

        if len(layouts) == 2:
            diff = diff_layouts(layouts["before"], layouts["after"])
            print("\n=== storage layout diff ===")
            print("added  :", diff.added)
            print("removed:", diff.removed)
            print("moved  :", diff.moved)
            print("retyped:", diff.retyped)
            print("unchanged:", diff.unchanged)
            print("BREAKING:", diff.is_breaking)


if __name__ == "__main__":
    asyncio.run(main())
