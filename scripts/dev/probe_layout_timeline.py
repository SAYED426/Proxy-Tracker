"""Validate the storage-layout detector across the whole Aave V3 Pool timeline."""

from __future__ import annotations

import asyncio

import httpx

from proxy_tracker.layout import diff_layouts, fetch_storage_layout

BS = "https://eth.blockscout.com"

VERSIONS = [
    "0xfcc00a1e250644d89af0df661bc6f04891e21585",
    "0xf1cd4193bbc1ad4a23e833170f49d60f3d35a621",
    "0x5faab9e1adbddad0a08734be8a52185fd6558e14",
    "0x34339f94350ec5274ea44d0c37dae9e968c44081",
    "0x1f64488c2c4686771dafa75915274d27878b667a",
    "0xef434e4573b90b6ecd4a00f4888381e4d0cc5ccd",
    "0x9aeb8aaa1ca38634aa8c0c8933e7fb4d61091327",
    "0x947f0054faed3481ff4e76ca35f12fbe36cc665b",
    "0x97287a4f35e583d924f78ad88db8afce1379189a",
    "0x8147b99df7672a21809c9093e6f6ce1a60f119bd",
    "0x728a138a4823392c2efa55e028d434f526fe03cf",
]


async def main() -> None:
    layouts = {}
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as client:
        for addr in VERSIONS:
            r = await client.get(f"{BS}/api/v2/smart-contracts/{addr}")
            if r.status_code != 200:
                print(f"{addr[:10]}: source unavailable")
                continue
            body = r.json()
            body["address"] = addr
            lay = await fetch_storage_layout(body, addr)
            if lay is None:
                print(f"{addr[:10]}: layout unavailable")
                continue
            layouts[addr] = lay
            print(f"{addr[:10]}: {len(lay.variables)} variables")

    print("\n=== consecutive layout diffs ===")
    for i in range(len(VERSIONS) - 1):
        a, b = VERSIONS[i], VERSIONS[i + 1]
        if a not in layouts or b not in layouts:
            continue
        d = diff_layouts(layouts[a], layouts[b])
        flag = "BREAKING" if d.is_breaking else ("changed" if not d.is_empty else "same")
        print(f"{a[:8]} -> {b[:8]}: {flag}")
        if d.added:
            print(f"    added   : {d.added}")
        if d.removed:
            print(f"    removed : {d.removed}")
        if d.moved:
            print(f"    moved   : {d.moved}")
        if d.retyped:
            for r in d.retyped:
                print(f"    retyped : {r['label']}")
                print(f"              from {str(r['from_type'])[:150]}")
                print(f"              to   {str(r['to_type'])[:150]}")


if __name__ == "__main__":
    asyncio.run(main())
