"""Proxy pattern detection.

Given an address, work out *what kind of proxy it is* and *where the
implementation pointer lives*. There is no universal answer: the pointer can be
in an EIP-1967 slot, an EIP-1822 slot, an OpenZeppelin v2 unstructured slot,
a beacon contract, a diamond facet map, or baked into the clone bytecode itself.

Detection strategy
------------------
1. Read every known implementation slot in one batched RPC round trip.
2. Fall back to calling the conventional accessor functions
   (``implementation()``, ``getProxyImplementation()``, ``masterCopy()``,
   ``beacon()``).
3. Recognise clone bytecode patterns (EIP-1167 / Solady) by inspecting the
   runtime code.
4. Classify EIP-1967 proxies into Transparent vs UUPS:
   * ``proxyType()`` returns 1 (transparent) or 2 (UUPS) when available.
   * Otherwise: a *Transparent* proxy hardcodes the **admin** slot in its own
     bytecode; a *UUPS* proxy does not (it stores the admin in the
     implementation's storage instead). Presence of the admin slot constant in
     proxy bytecode is therefore a reliable discriminator.
   * A UUPS *implementation* exposing ``upgradeToAndCall`` / ``proxiableUUID``
     corroborates the UUPS verdict.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from . import slots as S
from .rpc import RpcClient, RpcResponseError

log = logging.getLogger(__name__)

ZERO = "0x" + "0" * 40
ZERO32 = "0x" + "0" * 64


def _addr_from_slot(value: str) -> str | None:
    """Extract the address stored in an address-shaped storage slot."""
    if not value or value == ZERO32:
        return None
    raw = value[2:] if value.startswith("0x") else value
    if len(raw) < 40:
        return None
    candidate = "0x" + raw[-40:].lower()
    if candidate == ZERO:
        return None
    if candidate.startswith("0x000000000000000000000000"):
        # Still a valid address (precompile-ish), keep it.
        pass
    return candidate


def _decode_address_result(result: Any) -> str | None:
    if not isinstance(result, str) or result in ("0x", ""):
        return None
    raw = result[2:] if result.startswith("0x") else result
    if len(raw) < 64:
        return None
    candidate = "0x" + raw[-40:].lower()
    return None if candidate == ZERO else candidate


def _decode_uint(result: Any) -> int | None:
    if not isinstance(result, str) or result in ("0x", ""):
        return None
    try:
        return int(result, 16)
    except ValueError:
        return None


@dataclass
class ProxyInfo:
    address: str
    chain_id: int
    kind: str = "unknown"
    label: str = "Unknown"
    slot: str | None = None
    implementation: str | None = None
    admin: str | None = None
    beacon: str | None = None
    is_upgradeable: bool = False
    implementation_source: str = "none"
    code_size: int = 0
    notes: list[str] = field(default_factory=list)
    raw_slots: dict[str, str] = field(default_factory=dict)
    detected_selectors: list[str] = field(default_factory=list)

    @property
    def is_proxy(self) -> bool:
        return self.kind != "not_proxy"

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "chain_id": self.chain_id,
            "kind": self.kind,
            "label": self.label,
            "slot": self.slot,
            "implementation": self.implementation,
            "admin": self.admin,
            "beacon": self.beacon,
            "is_upgradeable": self.is_upgradeable,
            "implementation_source": self.implementation_source,
            "code_size": self.code_size,
            "notes": list(self.notes),
            "raw_slots": dict(self.raw_slots),
            "detected_selectors": list(self.detected_selectors),
        }


# --------------------------------------------------------------------------
# Clone (EIP-1167 / Solady) bytecode parsing
# --------------------------------------------------------------------------

def extract_clone_implementation(code_hex: str) -> str | None:
    """Pull the embedded implementation address out of clone runtime code.

    Every clone shape (canonical ERC-1167, the solc-compiled variant and the
    Solady LibClone variants) ends with the same constant, and the
    implementation address is always the 20 bytes immediately before it.
    """
    code = bytes.fromhex(code_hex[2:] if code_hex.startswith("0x") else code_hex)
    suffix = S.EIP1167_SUFFIX
    idx = code.rfind(suffix)
    if idx >= 20:
        addr = code[idx - 20: idx]
        if addr != bytes(20):
            return "0x" + addr.hex()
    return None


def looks_like_clone(code_hex: str) -> bool:
    code = bytes.fromhex(code_hex[2:] if code_hex.startswith("0x") else code_hex)
    if len(code) < S.EIP1167_MIN_LENGTH:
        return False
    if code.startswith(S.EIP1167_PREFIX) or code.startswith(S.EIP1167_CANONICAL_PREFIX):
        return True
    if any(code.startswith(p) for p in S.SOLADY_PREFIXES):
        return True
    return S.EIP1167_SUFFIX in code


# --------------------------------------------------------------------------
# Selector extraction from bytecode (lightweight dispatcher scan)
# --------------------------------------------------------------------------

def extract_selectors(code_hex: str, limit: int = 4096) -> set[str]:
    """Best-effort extraction of 4-byte function selectors from runtime code.

    Scans the dispatcher region for ``PUSH4 <selector>`` immediates that are
    compared with ``EQ`` -- the standard Solidity dispatch shape. This is a
    heuristic (it can pick up a few false positives from non-dispatch code),
    but it is accurate enough to diff two implementations of the same contract.
    """
    code = bytes.fromhex(code_hex[2:] if code_hex.startswith("0x") else code_hex)
    region = code[:limit]
    found: set[str] = set()

    i = 0
    n = len(region)
    while i < n:
        op = region[i]
        if op == 0x63 and i + 5 <= n:  # PUSH4
            sel = region[i + 1: i + 5]
            # look ahead a few ops for EQ (0x14) or a JUMPI after EQ
            j = i + 5
            window = region[j: j + 12]
            if 0x14 in window:  # EQ opcode present nearby
                found.add("0x" + sel.hex())
            i = j
            continue
        if 0x60 <= op <= 0x7F:  # PUSH1..PUSH32
            i += 1 + (op - 0x5F)
            continue
        i += 1
    return found


# --------------------------------------------------------------------------
# Main detection
# --------------------------------------------------------------------------

async def detect_proxy(rpc: RpcClient, address: str, chain_id: int) -> ProxyInfo:
    """Detect the proxy pattern at ``address``."""
    address = address.lower()
    info = ProxyInfo(address=address, chain_id=chain_id)

    code = await rpc.get_code(address)
    info.code_size = (len(code) - 2) // 2
    if info.code_size == 0:
        info.kind = "not_contract"
        info.label = "Not a contract"
        info.notes.append("No bytecode at this address on this chain.")
        return info

    # 1. Read every known slot in one batch.
    slot_names = list(S.KNOWN_SLOTS.keys())
    slot_values = await rpc.batch(
        [("eth_getStorageAt", [address, S.KNOWN_SLOTS[name], "latest"]) for name in slot_names]
    )
    for name, value in zip(slot_names, slot_values, strict=True):
        if isinstance(value, str):
            info.raw_slots[name] = value

    def slot_addr(name: str) -> str | None:
        return _addr_from_slot(info.raw_slots.get(name, ZERO32))

    impl_slot = slot_addr("eip1967_implementation")
    admin_slot = slot_addr("eip1967_admin")
    beacon_slot = slot_addr("eip1967_beacon")
    eip1822 = slot_addr("eip1822_proxiable")
    zeppelinos = slot_addr("zeppelinos_implementation")

    # 2. Conventional accessor calls.
    accessor_calls = [
        ("implementation()", S.SEL_IMPLEMENTATION),
        ("getProxyImplementation()", S.SEL_GET_PROXY_IMPLEMENTATION),
        ("masterCopy()", S.SEL_MASTERCOPY),
        ("beacon()", S.SEL_BEACON),
        ("proxyType()", S.SEL_PROXY_TYPE),
        ("admin()", S.SEL_ADMIN),
        ("getProxyAdmin()", S.SEL_GET_PROXY_ADMIN),
    ]
    accessor_results = await rpc.batch(
        [("eth_call", [{"to": address, "data": sel}, "latest"]) for _, sel in accessor_calls]
    )
    accessors: dict[str, Any] = {}
    reverted: set[str] = set()
    for (name, _), res in zip(accessor_calls, accessor_results, strict=True):
        if isinstance(res, str) and res != "0x":
            accessors[name] = res
        elif isinstance(res, RpcResponseError):
            reverted.add(name)

    proxy_type = _decode_uint(accessors.get("proxyType()"))
    proxy_selectors = extract_selectors(code)

    # 3. Classify.
    if beacon_slot:
        info.kind = "eip1967_beacon"
        info.label = "EIP-1967 Beacon Proxy"
        info.slot = S.EIP1967_BEACON_SLOT
        info.beacon = beacon_slot
        info.implementation_source = "beacon"
        info.is_upgradeable = True
        info.notes.append(
            "Beacon proxy: the implementation is resolved through the beacon contract. "
            "Upgrades to the beacon change the implementation for every beacon proxy at once."
        )
        beacon_impl = await _beacon_implementation(rpc, beacon_slot)
        if beacon_impl:
            info.implementation = beacon_impl
        admin_slot_value = slot_addr("eip1967_admin")
        if admin_slot_value:
            info.admin = admin_slot_value

    elif impl_slot:
        info.kind = "eip1967"
        info.slot = S.EIP1967_IMPLEMENTATION_SLOT
        info.implementation = impl_slot
        info.implementation_source = "slot"
        info.admin = admin_slot
        info.is_upgradeable = True
        await info._classify_eip1967(rpc, code, proxy_type, proxy_selectors, accessors, reverted)

    elif eip1822:
        info.kind = "eip1822_uups"
        info.label = "EIP-1822 UUPS Proxy"
        info.slot = S.EIP1822_PROXIABLE_SLOT
        info.implementation = eip1822
        info.implementation_source = "slot"
        info.is_upgradeable = True
        info.notes.append("EIP-1822 (UUPSProxiable) implementation slot.")

    elif zeppelinos:
        info.kind = "zeppelinos"
        info.label = "OpenZeppelin v2/v3 (ZeppelinOS) Proxy"
        info.slot = S.ZEPPELINOS_IMPLEMENTATION_SLOT
        info.implementation = zeppelinos
        info.implementation_source = "slot"
        info.is_upgradeable = True
        info.notes.append("Legacy unstructured-storage proxy (OZ v2/v3).")

    elif looks_like_clone(code):
        embedded = extract_clone_implementation(code)
        info.kind = "clone"
        info.label = "Minimal Proxy (EIP-1167 / Solady clone)"
        info.implementation = embedded
        info.implementation_source = "clone-bytecode"
        info.is_upgradeable = False
        info.notes.append(
            "Clone proxy: the implementation is baked into the bytecode and cannot be "
            "upgraded in place. Clones are usually deployed per-position, so expect "
            "many sibling addresses sharing one implementation."
        )

    else:
        # No slot found. It may still be a diamond (EIP-2535) which stores facets
        # in a mapping rather than a single slot.
        selectors = extract_selectors(code)
        info.detected_selectors = sorted(selectors)
        if S.SEL_DIAMOND_CUT in selectors or S.SEL_FACET_ADDRESSES in selectors:
            info.kind = "diamond"
            info.label = "EIP-2535 Diamond Proxy"
            info.slot = S.EIP2535_DIAMOND_STORAGE_SLOT
            info.is_upgradeable = True
            info.implementation_source = "facets"
            info.notes.append(
                "Diamond proxy: implementations are 'facets'. The facet set changes over "
                "time, so the history is a facet timeline rather than a single address."
            )
        else:
            # Fall back to accessor-derived implementation.
            for name in ("implementation()", "getProxyImplementation()", "masterCopy()"):
                if name in accessors:
                    impl = _decode_address_result(accessors[name])
                    if impl:
                        info.kind = "proxy_custom"
                        info.label = f"Proxy (implementation via {name})"
                        info.implementation = impl
                        info.implementation_source = "call"
                        info.is_upgradeable = True
                        info.notes.append(
                            "No standard slot was set, but the proxy exposes an "
                            "implementation accessor."
                        )
                        break

    if info.kind == "not_proxy":
        info.kind = "not_proxy"
        info.label = "Not a proxy"
        info.notes.append(
            "No known proxy slot is set, no clone pattern found, and no implementation "
            "accessor responded. This looks like a regular contract."
        )

    # 4. Resolve the implementation through accessors when the slot did not give it.
    if info.implementation is None and info.kind != "not_proxy":
        for name in ("implementation()", "getProxyImplementation()", "masterCopy()"):
            if name in accessors:
                impl = _decode_address_result(accessors[name])
                if impl:
                    info.implementation = impl
                    info.implementation_source = "call"
                    break

    # 5. Flag known non-upgradeable singletons (Gnosis Safe).
    if info.implementation and info.implementation in S.SAFE_SINGLETONS:
        info.kind = "gnosis_safe"
        info.label = "Gnosis Safe Proxy"
        info.is_upgradeable = False
        info.notes.append(
            f"Implements Gnosis Safe singleton {S.SAFE_SINGLETONS[info.implementation]}. "
            "Safe proxies are technically proxies but the singleton is effectively fixed."
        )

    # 6. OpenZeppelin's ProxyAdmin contract also knows the implementation.
    #    For a Transparent proxy the admin holds the pointer, so read it from there
    #    as a cross-check.
    if info.admin and info.implementation:
        via_admin = await _proxy_admin_implementation(rpc, info.admin, info.address)
        if via_admin and via_admin != info.implementation:
            info.notes.append(
                f"ProxyAdmin {info.admin} reports implementation {via_admin}, which "
                f"differs from the slot value {info.implementation}."
            )

    return info


async def _proxy_admin_implementation(rpc: RpcClient, admin: str, proxy: str) -> str | None:
    """Call ``getProxyImplementation(proxy)`` on an OpenZeppelin ProxyAdmin."""
    call_data = S.SEL_GET_PROXY_IMPLEMENTATION + proxy[2:].rjust(64, "0")
    try:
        res = await rpc.eth_call(admin, call_data)
    except Exception:  # noqa: BLE001
        return None
    return _decode_address_result(res)


async def _beacon_implementation(rpc: RpcClient, beacon: str) -> str | None:
    res = await rpc.eth_call(beacon, S.SEL_IMPLEMENTATION)
    return _decode_address_result(res)


# Attach the EIP-1967 subtype classifier to ProxyInfo.
async def _classify_eip1967(
    self: ProxyInfo,
    rpc: RpcClient,
    code: str,
    proxy_type: int | None,
    proxy_selectors: set[str],
    accessors: dict[str, Any],
    reverted: set[str],
) -> None:
    code_bytes = bytes.fromhex(code[2:] if code.startswith("0x") else code)

    # The decisive signal: does the proxy itself expose admin management?
    #  * Transparent / admin-gated proxies expose changeAdmin() and/or admin().
    #  * UUPS proxies expose neither - the implementation holds the rights.
    exposes_admin = bool(
        proxy_selectors & {S.SEL_CHANGE_ADMIN, S.SEL_ADMIN, S.SEL_GET_PROXY_ADMIN}
    )
    exposes_upgrade = bool(
        proxy_selectors & {S.SEL_UPGRADE_TO, S.SEL_UPGRADE_TO_AND_CALL}
    )
    # A Transparent proxy gates implementation()/admin() behind `ifAdmin`, so
    # they revert for ordinary callers. That revert is only meaningful if the
    # selector actually exists in the proxy's dispatcher - otherwise the call
    # fell through to the implementation and reverted there for other reasons.
    gated = bool(
        reverted & {"admin()", "implementation()"}
        and (S.SEL_ADMIN in proxy_selectors or S.SEL_IMPLEMENTATION in proxy_selectors)
    )

    if exposes_admin or gated:
        self.kind = "eip1967_transparent"
        self.label = "EIP-1967 Transparent / Admin-Gated Proxy"
        if S.EIP1967_ADMIN_SLOT[2:] in code_bytes.hex():
            self.notes.append(
                "Proxy bytecode embeds the EIP-1967 admin slot constant: the canonical "
                "OpenZeppelin Transparent proxy. Upgrades are gated by the admin address."
            )
        elif gated:
            self.notes.append(
                "implementation()/admin() revert for non-admin callers, which is the "
                "Transparent proxy `ifAdmin` pattern. Upgrades are gated by an admin "
                "address rather than by the implementation."
            )
        else:
            self.notes.append(
                "Proxy exposes admin management but does not embed the EIP-1967 admin "
                "slot constant, so it stores the admin in its own storage. Upgrades "
                "are still gated by an admin address rather than by the implementation."
            )
    elif exposes_upgrade:
        self.kind = "eip1967_uups"
        self.label = "EIP-1967 UUPS Proxy"
        self.notes.append(
            "Proxy exposes upgradeToAndCall but no admin management, which is the UUPS "
            "pattern. The implementation contract holds the upgrade rights."
        )
    elif proxy_type == 1:
        self.kind = "eip1967_transparent"
        self.label = "EIP-1967 Transparent Proxy"
        self.notes.append("proxyType() reports a Transparent proxy (admin-controlled upgrades).")
    elif proxy_type == 2:
        self.kind = "eip1967_uups"
        self.label = "EIP-1967 UUPS Proxy"
        self.notes.append("proxyType() reports a UUPS proxy (implementation-controlled upgrades).")
    else:
        self.kind = "eip1967_uups"
        self.label = "EIP-1967 UUPS Proxy"
        self.notes.append(
            "No admin management surface on the proxy and no upgradeToAndCall in its "
            "dispatcher: treated as a UUPS proxy, where the implementation controls "
            "upgrades."
        )

    # Resolve the admin address when it is not in the EIP-1967 slot.
    if not self.admin:
        for name in ("admin()", "getProxyAdmin()"):
            if name in accessors:
                admin = _decode_address_result(accessors[name])
                if admin:
                    self.admin = admin
                    self.notes.append(
                        f"Admin resolved via {name} (the EIP-1967 admin slot is empty)."
                    )
                    break

    # Corroborate with the implementation's own surface.
    if self.implementation:
        try:
            impl_code = await rpc.get_code(self.implementation)
        except Exception:  # noqa: BLE001
            impl_code = "0x"
        if impl_code and impl_code != "0x":
            impl_selectors = extract_selectors(impl_code)
            self.detected_selectors = sorted(impl_selectors)
            if impl_selectors & {S.SEL_INTERFACE_ID}:
                self.notes.append(
                    "Implementation exposes proxiableUUID(), confirming UUPS-style "
                    "upgrade control."
                )
            elif impl_selectors & S.UUPS_MARKERS:
                self.notes.append(
                    "Implementation exposes UUPS markers (upgradeToAndCall / proxiableUUID)."
                )
            elif S.SEL_CHANGE_ADMIN in impl_selectors:
                self.notes.append(
                    "Implementation exposes changeAdmin(), consistent with admin-gated upgrades."
                )
            else:
                self.notes.append(
                    "Implementation exposes no upgrade surface of its own; upgrade rights "
                    "live with the proxy's admin."
                )


ProxyInfo._classify_eip1967 = _classify_eip1967  # type: ignore[attr-defined]
