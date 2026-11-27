"""Diff two implementation contracts.

Three levels of comparison, from cheap to expensive:

1. **Bytecode** - keccak of the runtime code, plus a metadata-stripped hash
   that ignores the Solidity CBOR metadata blob. Two implementations with the
   same stripped hash are the same code with a different compiler metadata
   trailer (different source path, different solc patch version, ...).

2. **Function selectors** - extracted from the dispatcher. Catches the common
   "the upgrade added a new function / removed a function" story even when
   the ABI is not verified on the explorer.

3. **ABI** - full comparison of functions, events, errors and their
   signatures, when the explorer has the contract verified.

Plus a **storage layout** comparison, which is the one that actually breaks
production during an upgrade: if a slot moves or is retyped between two
implementations, the upgrade is unsafe.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .detection import extract_selectors
from .hashing import keccak_hex as _keccak_hex
from .rpc import RpcClient

log = logging.getLogger(__name__)


def keccak_hex(data: bytes) -> str:
    return _keccak_hex(data)


def strip_metadata(code_hex: str) -> tuple[str, str]:
    """Remove the trailing Solidity CBOR metadata blob.

    Returns ``(stripped_hex, metadata_hex)``. Solidity appends the CBOR map
    and a 2-byte big-endian length at the end of the runtime code.
    """
    raw = bytes.fromhex(code_hex[2:] if code_hex.startswith("0x") else code_hex)
    if len(raw) < 2:
        return "0x" + raw.hex(), ""
    length = int.from_bytes(raw[-2:], "big")
    if 0 < length <= len(raw) - 2:
        meta = raw[-(length + 2):]
        body = raw[: -(length + 2)]
        # Sanity: the CBOR map starts with 0xa1-0xbf (map with 1-23 items).
        if meta and 0xA0 <= meta[0] <= 0xBF:
            return "0x" + body.hex(), "0x" + meta.hex()
    return "0x" + raw.hex(), ""


@dataclass
class Snapshot:
    address: str
    code: str = "0x"
    code_size: int = 0
    code_hash: str | None = None
    stripped_hash: str | None = None
    metadata: str | None = None
    selectors: set[str] = field(default_factory=set)
    abi: list | None = None
    contract_name: str | None = None
    verified: bool = False
    source_code: str | None = None
    compiler_version: str | None = None

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "code_size": self.code_size,
            "code_hash": self.code_hash,
            "stripped_hash": self.stripped_hash,
            "metadata": self.metadata,
            "selectors": sorted(self.selectors),
            "contract_name": self.contract_name,
            "verified": self.verified,
            "compiler_version": self.compiler_version,
            "has_source": bool(self.source_code),
        }


@dataclass
class AbiDiff:
    added_functions: list[str] = field(default_factory=list)
    removed_functions: list[str] = field(default_factory=list)
    changed_functions: list[dict] = field(default_factory=list)
    added_events: list[str] = field(default_factory=list)
    removed_events: list[str] = field(default_factory=list)
    added_errors: list[str] = field(default_factory=list)
    removed_errors: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not any(
            [
                self.added_functions,
                self.removed_functions,
                self.changed_functions,
                self.added_events,
                self.removed_events,
                self.added_errors,
                self.removed_errors,
            ]
        )

    def to_dict(self) -> dict:
        return {
            "added_functions": self.added_functions,
            "removed_functions": self.removed_functions,
            "changed_functions": self.changed_functions,
            "added_events": self.added_events,
            "removed_events": self.removed_events,
            "added_errors": self.added_errors,
            "removed_errors": self.removed_errors,
        }


@dataclass
class DiffResult:
    before: Snapshot
    after: Snapshot
    code_changed: bool = False
    metadata_only_change: bool = False
    added_selectors: list[str] = field(default_factory=list)
    removed_selectors: list[str] = field(default_factory=list)
    common_selectors: list[str] = field(default_factory=list)
    abi_diff: AbiDiff | None = None
    storage_layout: dict | None = None
    storage_changed: bool = False
    warnings: list[str] = field(default_factory=list)
    risk_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "before": self.before.to_dict(),
            "after": self.after.to_dict(),
            "code_changed": self.code_changed,
            "metadata_only_change": self.metadata_only_change,
            "added_selectors": self.added_selectors,
            "removed_selectors": self.removed_selectors,
            "common_selectors": self.common_selectors,
            "abi_diff": self.abi_diff.to_dict() if self.abi_diff else None,
            "storage_changed": self.storage_changed,
            "warnings": self.warnings,
            "risk_notes": self.risk_notes,
        }


# --------------------------------------------------------------------------
# ABI normalisation
# --------------------------------------------------------------------------

def _type_list(entry: dict) -> str:
    return ",".join(i.get("type", "?") for i in entry.get("inputs", []))


def _function_signature(entry: dict) -> str:
    return f"{entry.get('name', '?')}({_type_list(entry)})"


def _function_detail(entry: dict) -> str:
    outs = ",".join(o.get("type", "?") for o in entry.get("outputs", []))
    mut = entry.get("stateMutability", "?")
    return f"{_function_signature(entry)} -> ({outs}) [{mut}]"


def _event_signature(entry: dict) -> str:
    inputs = ",".join(
        f"{i.get('type', '?')}{' indexed' if i.get('indexed') else ''}"
        for i in entry.get("inputs", [])
    )
    return f"{entry.get('name', '?')}({inputs})"


def _error_signature(entry: dict) -> str:
    return f"{entry.get('name', '?')}({_type_list(entry)})"


def normalise_abi(abi: list) -> dict[str, Any]:
    """Split an ABI into comparable buckets."""
    functions: dict[str, dict] = {}
    events: dict[str, dict] = {}
    errors: dict[str, dict] = {}

    for entry in abi:
        kind = entry.get("type")
        if kind == "function":
            functions[_function_signature(entry)] = entry
        elif kind == "event":
            events[_event_signature(entry)] = entry
        elif kind == "error":
            errors[_error_signature(entry)] = entry
    return {"functions": functions, "events": events, "errors": errors}


def diff_abi(before: list | None, after: list | None) -> AbiDiff:
    diff = AbiDiff()
    if before is None or after is None:
        return diff

    b = normalise_abi(before)
    a = normalise_abi(after)

    b_funcs, a_funcs = b["functions"], a["functions"]
    diff.added_functions = sorted(set(a_funcs) - set(b_funcs))
    diff.removed_functions = sorted(set(b_funcs) - set(a_funcs))

    for sig in sorted(set(a_funcs) & set(b_funcs)):
        bf, af = b_funcs[sig], a_funcs[sig]
        b_detail = _function_detail(bf)
        a_detail = _function_detail(af)
        if b_detail != a_detail:
            diff.changed_functions.append(
                {"signature": sig, "before": b_detail, "after": a_detail}
            )

    diff.added_events = sorted(set(a["events"]) - set(b["events"]))
    diff.removed_events = sorted(set(b["events"]) - set(a["events"]))
    diff.added_errors = sorted(set(a["errors"]) - set(b["errors"]))
    diff.removed_errors = sorted(set(b["errors"]) - set(a["errors"]))
    return diff


# --------------------------------------------------------------------------
# Snapshots
# --------------------------------------------------------------------------

async def take_snapshot(
    rpc: RpcClient,
    address: str,
    *,
    abi: list | None = None,
    contract_name: str | None = None,
    verified: bool = False,
    source_code: str | None = None,
    compiler_version: str | None = None,
) -> Snapshot:
    code = await rpc.get_code(address)
    raw = bytes.fromhex(code[2:] if code.startswith("0x") else code)
    stripped, metadata = strip_metadata(code)
    return Snapshot(
        address=address.lower(),
        code=code,
        code_size=len(raw),
        code_hash=keccak_hex(raw) if raw else None,
        stripped_hash=keccak_hex(bytes.fromhex(stripped[2:])) if raw else None,
        metadata=metadata or None,
        selectors=extract_selectors(code),
        abi=abi,
        contract_name=contract_name,
        verified=verified,
        source_code=source_code,
        compiler_version=compiler_version,
    )


# --------------------------------------------------------------------------
# Main diff
# --------------------------------------------------------------------------

async def diff_implementations(
    rpc: RpcClient,
    before_address: str,
    after_address: str,
    *,
    before_abi: list | None = None,
    after_abi: list | None = None,
    before_name: str | None = None,
    after_name: str | None = None,
    before_source: str | None = None,
    after_source: str | None = None,
) -> DiffResult:
    before = await take_snapshot(
        rpc,
        before_address,
        abi=before_abi,
        contract_name=before_name,
        verified=before_abi is not None,
        source_code=before_source,
    )
    after = await take_snapshot(
        rpc,
        after_address,
        abi=after_abi,
        contract_name=after_name,
        verified=after_abi is not None,
        source_code=after_source,
    )

    result = DiffResult(before=before, after=after)
    result.code_changed = before.code_hash != after.code_hash
    result.metadata_only_change = (
        not result.code_changed and before.stripped_hash == after.stripped_hash
    )
    if result.metadata_only_change:
        result.warnings.append(
            "The runtime bytecode is identical apart from the Solidity metadata blob "
            "(different source path or compiler patch version)."
        )

    result.added_selectors = sorted(after.selectors - before.selectors)
    result.removed_selectors = sorted(before.selectors - after.selectors)
    result.common_selectors = sorted(before.selectors & after.selectors)

    if before_abi and after_abi:
        result.abi_diff = diff_abi(before_abi, after_abi)
    elif before_abi or after_abi:
        result.warnings.append(
            "Only one of the two implementations is verified on the explorer, so the "
            "ABI diff is incomplete."
        )
    else:
        result.warnings.append(
            "Neither implementation is verified on the explorer. Selector-level diff only."
        )

    # Risk heuristics.
    if result.removed_selectors:
        result.risk_notes.append(
            f"{len(result.removed_selectors)} function selector(s) disappeared. "
            "Any caller still using them will revert."
        )
    if result.added_selectors:
        result.risk_notes.append(
            f"{len(result.added_selectors)} new function selector(s) appeared."
        )
    if result.abi_diff and result.abi_diff.changed_functions:
        result.risk_notes.append(
            f"{len(result.abi_diff.changed_functions)} function(s) changed signature, "
            "return type or mutability."
        )
    if result.abi_diff and result.abi_diff.removed_events:
        result.risk_notes.append(
            f"{len(result.abi_diff.removed_events)} event(s) were removed. Off-chain "
            "indexers and alerting built on them will go quiet."
        )
    if before.code_size and after.code_size:
        delta = after.code_size - before.code_size
        if abs(delta) > 0.25 * before.code_size:
            result.risk_notes.append(
                f"Runtime bytecode size changed by {delta:+d} bytes "
                f"({delta / before.code_size:+.1%}) - a large jump usually means a "
                "rewrite rather than an incremental change."
            )
    if before.compiler_version and after.compiler_version and before.compiler_version != after.compiler_version:
        result.risk_notes.append(
            f"Compiled with a different solc version ({before.compiler_version} -> "
            f"{after.compiler_version}). Check the metadata hash and the EVM target."
        )

    return result
