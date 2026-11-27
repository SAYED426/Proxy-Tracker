"""Print the actual selector/slot values so the tests can assert reality."""

from __future__ import annotations

from proxy_tracker import slots as S
from proxy_tracker.detection import looks_like_clone, extract_clone_implementation

print("selectors:")
for name in (
    "SEL_UPGRADE_TO",
    "SEL_UPGRADE_TO_AND_CALL",
    "SEL_CHANGE_ADMIN",
    "SEL_ADMIN",
    "SEL_IMPLEMENTATION",
    "SEL_PROXY_TYPE",
    "SEL_INTERFACE_ID",
    "SEL_BEACON",
    "SEL_MASTERCOPY",
    "SEL_GET_PROXY_ADMIN",
    "SEL_GET_PROXY_IMPLEMENTATION",
    "SEL_PROXY_ADMIN",
):
    print(f"  {name:32} {getattr(S, name)}")

print("\nreference (computed here):")
for sig in (
    "upgradeTo(address)",
    "upgradeToAndCall(address,bytes)",
    "changeAdmin(address)",
    "admin()",
    "implementation()",
    "proxyType()",
    "proxiableUUID()",
    "beacon()",
    "masterCopy()",
    "getProxyAdmin()",
    "getProxyImplementation()",
    "proxyAdmin()",
):
    print(f"  {sig:32} {S.selector(sig)}")

print("\nclone detection:")
code = "0x36372b07" + "11" * 20 + "5af43d82803e903d91602b57fd5bf3"
raw = bytes.fromhex(code[2:])
print(f"  code len       : {len(raw)} bytes")
print(f"  prefix const   : {S.EIP1167_PREFIX.hex()}")
print(f"  first 4 bytes  : {raw[:4].hex()}")
print(f"  startswith     : {raw.startswith(S.EIP1167_PREFIX)}")
print(f"  suffix present : {S.EIP1167_SUFFIX in raw}")
print(f"  looks_like     : {looks_like_clone(code)}")
print(f"  impl extracted : {extract_clone_implementation(code)}")
