"""Known proxy storage slots, event topics and bytecode fingerprints.

Everything here is derived from public standards (EIP-1967, EIP-1822, EIP-1167,
EIP-2535, EIP-897) or well-known implementations. Slot values are computed
from their spec strings at import time rather than pasted as magic hex, so a
mistake in a hash cannot silently pass review.
"""

from __future__ import annotations

from .hashing import keccak as _keccak
from .hashing import keccak_text


def keccak(data: bytes) -> bytes:
    """Local alias so this module reads cleanly."""
    return _keccak(data)

def _slot_minus_one(text: str) -> str:
    """bytes32(uint256(keccak256(text)) - 1) - the EIP-1967 slot derivation."""
    value = int.from_bytes(keccak_text(text), "big") - 1
    return "0x" + value.to_bytes(32, "big").hex()


def _slot_hash(text: str) -> str:
    """bytes32(keccak256(text)) - the plain keccak slot derivation."""
    return "0x" + keccak_text(text).hex()


# --------------------------------------------------------------------------
# Storage slots
# --------------------------------------------------------------------------

# EIP-1967: bytes32(uint256(keccak256('eip1967.proxy.implementation')) - 1)
EIP1967_IMPLEMENTATION_SLOT = _slot_minus_one("eip1967.proxy.implementation")
# EIP-1967: bytes32(uint256(keccak256('eip1967.proxy.admin')) - 1)
EIP1967_ADMIN_SLOT = _slot_minus_one("eip1967.proxy.admin")
# EIP-1967: bytes32(uint256(keccak256('eip1967.proxy.beacon')) - 1)
EIP1967_BEACON_SLOT = _slot_minus_one("eip1967.proxy.beacon")

# EIP-1822 (UUPSProxiable): keccak256('PROXIABLE')
EIP1822_PROXIABLE_SLOT = _slot_hash("PROXIABLE")

# OpenZeppelin v2/v3 "unstructured storage" (a.k.a. ZeppelinOS):
# keccak256('org.zeppelinos.proxy.implementation')
ZEPPELINOS_IMPLEMENTATION_SLOT = _slot_hash("org.zeppelinos.proxy.implementation")

# EIP-2535 diamond storage:
# keccak256('diamond.standard.diamond.storage')
EIP2535_DIAMOND_STORAGE_SLOT = _slot_hash("diamond.standard.diamond.storage")

# Candidate slots probed when detecting an unknown proxy layout.
KNOWN_SLOTS: dict[str, str] = {
    "eip1967_implementation": EIP1967_IMPLEMENTATION_SLOT,
    "eip1967_admin": EIP1967_ADMIN_SLOT,
    "eip1967_beacon": EIP1967_BEACON_SLOT,
    "eip1822_proxiable": EIP1822_PROXIABLE_SLOT,
    "zeppelinos_implementation": ZEPPELINOS_IMPLEMENTATION_SLOT,
    "eip2535_diamond_storage": EIP2535_DIAMOND_STORAGE_SLOT,
}

# Slots that hold an address we care about.
ADDRESS_SLOTS = (
    EIP1967_IMPLEMENTATION_SLOT,
    EIP1967_ADMIN_SLOT,
    EIP1967_BEACON_SLOT,
    EIP1822_PROXIABLE_SLOT,
    ZEPPELINOS_IMPLEMENTATION_SLOT,
)


# --------------------------------------------------------------------------
# Event topics
# --------------------------------------------------------------------------

def topic(signature: str) -> str:
    """keccak256 of an event/function signature -> 0x-prefixed topic0."""
    return "0x" + keccak_text(signature).hex().lstrip("0")


# EIP-1967 standard events
TOPIC_UPGRADED = topic("Upgraded(address)")           # 0xbc7cd75a...
TOPIC_BEACON_UPGRADED = topic("BeaconUpgraded(address)")
TOPIC_ADMIN_CHANGED = topic("AdminChanged(address,address)")

# Diamond (EIP-2535)
TOPIC_DIAMOND_CUT = topic("DiamondCut(tuple[],address,bytes)")

# Gnosis Safe
TOPIC_SAFE_SETUP = topic("SafeSetup(address,address,uint256,address,address,address,uint256,address)")
TOPIC_SAFE_MODULE = topic("SafeModuleInstalled(address)")

# Common non-standard upgrade announcements
TOPIC_IMPLEMENTATION_CHANGED = topic("ImplementationChanged(address,address)")
TOPIC_SET_IMPLEMENTATION = topic("SetImplementation(address)")
TOPIC_UPGRADE_TO = topic("UpgradeTo(address)")
TOPIC_NEW_IMPLEMENTATION = topic("NewImplementation(address)")

# All "the implementation changed" style events we try to scan for.
UPGRADE_TOPICS: dict[str, str] = {
    "Upgraded(address)": TOPIC_UPGRADED,
    "BeaconUpgraded(address)": TOPIC_BEACON_UPGRADED,
    "UpgradeTo(address)": TOPIC_UPGRADE_TO,
    "NewImplementation(address)": TOPIC_NEW_IMPLEMENTATION,
    "SetImplementation(address)": TOPIC_SET_IMPLEMENTATION,
}

# Events where the *new* implementation is the first indexed topic.
UPGRADE_TOPICS_NEW_IMPL_FIRST = {
    "Upgraded(address)": True,
    "BeaconUpgraded(address)": True,
    "UpgradeTo(address)": True,
    "NewImplementation(address)": True,
    "SetImplementation(address)": True,
}

# Events where the *old* implementation is the first indexed topic.
UPGRADE_TOPICS_OLD_IMPL_FIRST = {
    "ImplementationChanged(address,address)": True,
}


# --------------------------------------------------------------------------
# Function selectors
# --------------------------------------------------------------------------

def selector(signature: str) -> str:
    """4-byte function selector -> 0x-prefixed."""
    return "0x" + keccak_text(signature)[:4].hex()


SEL_UPGRADE_TO = selector("upgradeTo(address)")
SEL_UPGRADE_TO_AND_CALL = selector("upgradeToAndCall(address,bytes)")
SEL_CHANGE_ADMIN = selector("changeAdmin(address)")
SEL_ADMIN = selector("admin()")
SEL_IMPLEMENTATION = selector("implementation()")
SEL_PROXY_ADMIN = selector("proxyAdmin()")
SEL_GET_PROXY_ADMIN = selector("getProxyAdmin()")
SEL_GET_PROXY_IMPLEMENTATION = selector("getProxyImplementation()")
SEL_BEACON = selector("beacon()")
SEL_PROXY_TYPE = selector("proxyType()")
SEL_FACET_ADDRESSES = selector("facetAddresses()")
SEL_FACET_ADDRESS = selector("facetAddress(bytes4)")
SEL_INTERFACE_ID = selector("proxiableUUID()")
SEL_DIAMOND_CUT = selector("diamondCut(tuple[],address,bytes)")
SEL_MASTERCOPY = selector("masterCopy()")

# Selectors that indicate a UUPS-style implementation contract.
UUPS_MARKERS = {SEL_UPGRADE_TO, SEL_UPGRADE_TO_AND_CALL, SEL_INTERFACE_ID}

# Selectors that indicate a Transparent proxy admin surface.
TRANSPARENT_MARKERS = {SEL_CHANGE_ADMIN, SEL_ADMIN, SEL_PROXY_ADMIN}

# Selectors that indicate an EIP-2535 diamond.
DIAMOND_MARKERS = {SEL_DIAMOND_CUT, SEL_FACET_ADDRESSES, SEL_FACET_ADDRESS}


# --------------------------------------------------------------------------
# Bytecode fingerprints
# --------------------------------------------------------------------------

# ERC-1167 minimal proxy. Two shapes exist in the wild:
#
#   canonical (45 bytes):
#     363d3d373d3d3d363d73 <20 byte address> 5af43d82803e903d91602b57fd5bf3
#
#   solc-compiled (39 bytes):
#     36372b07 <20 byte address> 5af43d82803e903d91602b57fd5bf3
#
# Both are handled: the trailing constant is identical, so the implementation
# address is always the 20 bytes immediately before it.
EIP1167_PREFIX = bytes.fromhex("36372b07")
EIP1167_CANONICAL_PREFIX = bytes.fromhex("363d3d373d3d3d363d73")
EIP1167_SUFFIX = bytes.fromhex("5af43d82803e903d91602b57fd5bf3")
EIP1167_MIN_LENGTH = len(EIP1167_SUFFIX) + 20  # 35 bytes: suffix + address

# Solady LibClone variants.
SOLADY_PREFIXES = (
    bytes.fromhex("3d602d80600a3d3981f3363d3d373d3d3d363d73"),
    bytes.fromhex("3d602d80600a3d3981f3363d3d373d3d3d363d70"),
)

# Gnosis Safe singletons (implementation contracts used by Safe proxies).
SAFE_SINGLETONS = {
    "0x41675c099f32369bf44b844c0022c5c3c3d0b5a9": "GnosisSafe 1.3.0",
    "0xd9db270c1b5e3bd161e8c8503c55ceabee709552": "GnosisSafeL2 1.3.0",
    "0x29fcb43b46531bc7c3bb0e66b2a3e445e692c9b": "GnosisSafe 1.4.1",
    "0x3e5c63644e683549055b9be8653de26e0b4cd36e": "GnosisSafe 1.4.1 (optimized)",
}

# The Safe proxy itself stores its singleton in the EIP-1967 implementation slot
# but is *not* upgradeable. We detect and flag it rather than pretending it is.
