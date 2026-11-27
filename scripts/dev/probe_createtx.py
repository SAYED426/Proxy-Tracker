"""Probe: decode the creation transaction to recover the original implementation."""

from __future__ import annotations

import asyncio

import httpx

from proxy_tracker.rpc import RpcClient

TARGETS = {
    "aave-v3-pool": ("1", "0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2"),
    "aave-v2-pool": ("1", "0x7d2768dE32b0b80b7a3454c06BdAc94A69DDc7A9"),
}


async def main() -> None:
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        async with RpcClient(["https://ethereum-rpc.publicnode.com"], expected_chain_id=1) as rpc:
            for name, (cid, addr) in TARGETS.items():
                print(f"=== {name} ===")
                r = await client.get(
                    "https://eth.blockscout.com/api",
                    params={"module": "contract", "action": "getcontractcreation", "contractaddresses": addr},
                )
                creation = (r.json().get("result") or [{}])[0]
                tx_hash = creation.get("transactionHash")
                print("  creation tx:", tx_hash, "block:", creation.get("blockNumber"))

                sc = await client.get(f"https://eth.blockscout.com/api/v2/smart-contracts/{addr}")
                body = sc.json()
                creation_code = body.get("creation_bytecode") or ""
                init_len = len(creation_code) // 2
                print("  creation_bytecode bytes:", init_len)

                tx = await rpc.get_transaction(tx_hash)
                tx_input = tx.get("input") or "0x"
                print("  tx input bytes:", (len(tx_input) - 2) // 2)

                payload = tx_input[2:]
                args = payload[init_len * 2:]
                print("  args after init code:", args[:200] or "(empty)")

                # Every 32-byte word with a zero upper half is address-like.
                for label, blob in (("full-input", payload), ("args-only", args)):
                    found = []
                    for i in range(0, len(blob) - 63, 64):
                        word = blob[i: i + 64]
                        if word[:24] == "0" * 24 and word[24:] != "0" * 40:
                            found.append("0x" + word[24:].lower())
                    print(f"  {label} address-like ({len(found)}): {found[:8]}")

                # Which of them have code?
                for candidate in dict.fromkeys(found):
                    pass
                print()


if __name__ == "__main__":
    asyncio.run(main())
