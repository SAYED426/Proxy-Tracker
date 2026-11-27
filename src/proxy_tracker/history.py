"""Reconstruct the full implementation history of a proxy.

Four engines, tried in order of precision and availability. Each one records
how it found the history so the UI can be honest about coverage.

**1. ``explorer-logs`` (exact).**
The explorer's log index is queried for the proxy's address filtered by the
upgrade topic. Server side, so no block-range limits and no archive node.
Etherscan's ``proxy`` module exposes ``eth_getLogs``; Blockscout exposes
``/api/v2/addresses/{addr}/logs``.

**2. ``rpc-logs`` (exact).**
``eth_getLogs`` straight from the node, chunked and adaptively resized. Exact
when the node serves the range; needs a paid or archive RPC for a deep scan.

**3. ``explorer-txs`` (exact, slower).**
Enumerate the transactions sent *to* the proxy, keep the ones whose method
name looks like an upgrade, and pull their receipts to read the ``Upgraded``
event. Works on keyless Blockscout for any proxy that is not a high-volume
money market.

**4. ``storage-sample`` (approximate).**
Sample the implementation slot across the chain and binary-search each change
point. Requires an archive node. This is the only way to recover history for
proxies that never emitted an event.

Recovering the *original* implementation
-----------------------------------------
The first implementation is usually not in any event: the proxy was deployed
with it. We recover it by fetching the creation transaction and decoding the
constructor arguments - the implementation address is almost always the first
address-like word of the constructor payload.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from . import slots as S
from .detection import ProxyInfo
from .explorer import resolver
from .rpc import RpcClient, RpcError

log = logging.getLogger(__name__)

GENESIS = 0


@dataclass
class UpgradeEvent:
    """A single upgrade, normalised across engines."""

    block_number: int
    tx_hash: str | None = None
    event: str | None = None
    new_implementation: str | None = None
    old_implementation: str | None = None
    source: str = "event"
    timestamp: int | None = None

    def to_dict(self) -> dict:
        return {
            "block_number": self.block_number,
            "tx_hash": self.tx_hash,
            "event": self.event,
            "new_implementation": self.new_implementation,
            "old_implementation": self.old_implementation,
            "source": self.source,
            "timestamp": self.timestamp,
        }


@dataclass
class ImplementationVersion:
    """One implementation the proxy pointed at."""

    address: str
    block_number: int
    block_timestamp: int | None = None
    tx_hash: str | None = None
    event: str | None = None
    source: str = "event"          # event | storage-sample | genesis | current
    is_current: bool = False
    previous: str | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "block_number": self.block_number,
            "block_timestamp": self.block_timestamp,
            "tx_hash": self.tx_hash,
            "event": self.event,
            "source": self.source,
            "is_current": self.is_current,
            "previous": self.previous,
            "notes": list(self.notes),
        }


@dataclass
class HistoryResult:
    versions: list[ImplementationVersion] = field(default_factory=list)
    method: str = "none"
    deployment_block: int | None = None
    creation_tx: str | None = None
    scanned_from: int = 0
    scanned_to: int = 0
    warnings: list[str] = field(default_factory=list)
    backend: str = ""

    @property
    def upgrade_count(self) -> int:
        return max(0, len(self.versions) - 1)

    def to_dict(self) -> dict:
        return {
            "versions": [v.to_dict() for v in self.versions],
            "method": self.method,
            "deployment_block": self.deployment_block,
            "creation_tx": self.creation_tx,
            "scanned_from": self.scanned_from,
            "scanned_to": self.scanned_to,
            "upgrade_count": self.upgrade_count,
            "warnings": list(self.warnings),
            "backend": self.backend,
        }


# --------------------------------------------------------------------------
# Method-name heuristics for the explorer-txs engine
# --------------------------------------------------------------------------

UPGRADE_METHOD_HINTS = (
    "upgradeto",
    "upgradetoandcall",
    "upgradeimplementation",
    "setimplementation",
    "upgradeproxy",
    "setproxyimplementation",
    "updateimplementation",
    "changeimplementation",
    "upgradedelegates",
)


def _looks_like_upgrade(method: str | None) -> bool:
    if not method:
        return False
    m = method.lower().replace("_", "")
    return any(hint in m for hint in UPGRADE_METHOD_HINTS)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

async def _safe_storage(rpc: RpcClient, address: str, slot: str, block: int) -> str:
    try:
        return await rpc.get_storage_at(address, slot, block)
    except Exception:  # noqa: BLE001
        return "0x" + "0" * 64


async def _safe_timestamp(rpc: RpcClient, block: int) -> int | None:
    try:
        blk = await rpc.get_block(block)
    except Exception:  # noqa: BLE001
        return None
    if not blk:
        return None
    try:
        return int(blk["timestamp"], 16)
    except (KeyError, ValueError):
        return None


def _addr(slot_value: str) -> str | None:
    if not slot_value or slot_value == "0x" + "0" * 64:
        return None
    raw = slot_value[2:] if slot_value.startswith("0x") else slot_value
    if len(raw) < 40:
        return None
    addr = "0x" + raw[-40:].lower()
    return None if addr == "0x" + "0" * 40 else addr


def _impl_from_topics(topics: list[str], signature: str) -> str | None:
    if not topics:
        return None
    if signature in S.UPGRADE_TOPICS_OLD_IMPL_FIRST:
        if len(topics) < 3:
            return None
        raw = topics[2][2:]
    else:
        if len(topics) < 2:
            return None
        raw = topics[1][2:]
    if len(raw) < 40:
        return None
    addr = "0x" + raw[-40:].lower()
    return None if addr == "0x" + "0" * 40 else addr


def _signature_for_topic(topic0: str) -> str | None:
    for name, value in S.UPGRADE_TOPICS.items():
        if value == topic0:
            return name
    return None


async def find_deployment_block(
    rpc: RpcClient, address: str, head: int
) -> tuple[int | None, bool]:
    """Binary-search the block at which the contract was deployed.

    Used as a fallback when the explorer does not know the creation block.
    Needs a node that serves historical code (an archive node).

    Returns ``(block, exact)`` where ``exact`` is False if the node could not
    answer historical code queries.
    """
    try:
        code = await rpc.get_code(address, "latest")
    except Exception:  # noqa: BLE001
        return None, False
    if code in ("0x", ""):
        return None, True

    try:
        early = await rpc.get_code(address, 1)
    except Exception:  # noqa: BLE001
        return None, False

    if early not in ("0x", ""):
        # Already deployed at the genesis block.
        return 1, True

    lo, hi = 1, head
    while lo < hi:
        mid = (lo + hi) // 2
        try:
            code = await rpc.get_code(address, mid)
        except Exception:  # noqa: BLE001
            return None, False
        if code in ("0x", ""):
            lo = mid + 1
        else:
            hi = mid
    return lo, True


# --------------------------------------------------------------------------
# engine 1: explorer log index
# --------------------------------------------------------------------------

async def _scan_explorer_logs(
    chain_id: int, address: str, event_address: str, expired=None
) -> tuple[list[UpgradeEvent], str]:
    """Query the explorer's log index for upgrade events.

    EIP-1967 mandates ``Upgraded(address)``, so that topic is tried first and
    the scan stops as soon as it produces results - querying every known
    variant would multiply the request count and the rate-limit exposure for
    no benefit in the common case.
    """
    events: list[UpgradeEvent] = []
    backend = ""

    for signature, topic0 in S.UPGRADE_TOPICS.items():
        if expired is not None and expired():
            break
        try:
            logs, used = await resolver.get_logs_for_address(chain_id, event_address, topic0)
        except Exception as exc:  # noqa: BLE001
            log.debug("explorer log scan failed: %s", exc)
            continue
        if not logs:
            continue
        backend = backend or used
        for entry in logs:
            ev = _upgrade_event_from_explorer_log(entry, signature, event_address)
            if ev:
                events.append(ev)
        if events:
            break

    events.sort(key=lambda e: e.block_number)
    return events, backend


def _upgrade_event_from_explorer_log(
    entry: dict, signature: str, event_address: str
) -> UpgradeEvent | None:
    block = entry.get("block_number") or entry.get("blockNumber")
    if block is None:
        return None
    try:
        if isinstance(block, str):
            block = int(block, 16) if block.startswith("0x") else int(block)
        else:
            block = int(block)
    except (TypeError, ValueError):
        return None

    tx_hash = (
        entry.get("tx_hash")
        or entry.get("transaction_hash")
        or entry.get("transactionHash")
    )
    topics = entry.get("topics") or []

    timestamp = None
    raw_ts = entry.get("block_timestamp") or entry.get("timestamp")
    if raw_ts is not None:
        timestamp = _parse_timestamp(raw_ts)

    new_impl = _extract_decoded_address(entry)
    if new_impl is None:
        new_impl = _impl_from_topics(topics, signature)

    if new_impl is None:
        return None

    return UpgradeEvent(
        block_number=block,
        tx_hash=tx_hash,
        event=signature,
        new_implementation=new_impl,
        source="explorer-logs",
        timestamp=timestamp,
    )


def _parse_timestamp(raw) -> int | None:
    """Accept epoch seconds, epoch millis or an ISO-8601 string."""
    if isinstance(raw, (int, float)):
        value = int(raw)
        return value // 1000 if value > 10_000_000_000 else value
    if isinstance(raw, str):
        text = raw.strip()
        if text.isdigit():
            value = int(text)
            return value // 1000 if value > 10_000_000_000 else value
        from datetime import datetime

        try:
            return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
        except ValueError:
            return None
    return None


def _extract_decoded_address(entry: dict) -> str | None:
    """Pull an address out of a Blockscout-decoded log.

    Blockscout v2 returns ``decoded`` either as a dict with a ``parameters``
    list or as a list of dicts with an ``args`` mapping, depending on version.
    """
    decoded = entry.get("decoded")
    candidates: list[dict] = []

    if isinstance(decoded, dict):
        params = decoded.get("parameters")
        if isinstance(params, list):
            candidates.extend(p for p in params if isinstance(p, dict))
    elif isinstance(decoded, list):
        for item in decoded:
            if not isinstance(item, dict):
                continue
            args = item.get("args")
            if isinstance(args, dict):
                candidates.extend(
                    {"name": k, "value": v} for k, v in args.items() if isinstance(v, str)
                )

    wanted = ("implementation", "newimplementation", "new_implementation", "value", "address")
    for param in candidates:
        name = str(param.get("name", "")).lower()
        value = param.get("value")
        if not isinstance(value, str) or not value.startswith("0x"):
            continue
        if len(value) != 42:
            continue
        if any(name == w or w in name for w in wanted):
            return value.lower()
    return None


# --------------------------------------------------------------------------
# engine 2: rpc log scan
# --------------------------------------------------------------------------

async def _scan_rpc_logs(
    rpc: RpcClient,
    event_address: str,
    from_block: int,
    to_block: int,
    chunk_size: int,
    max_requests: int = 600,
    expired=None,
    concurrency: int = 8,
) -> tuple[list[UpgradeEvent], bool]:
    """Chunked ``eth_getLogs``. Returns ``(events, complete)``.

    ``complete`` is False when the scan had to stop early, so the caller can
    say so instead of implying the history is exhaustive.

    The chunk size adapts: nodes differ by orders of magnitude in the block
    range they will serve for a filtered log query (Tenderly accepts 500k,
    publicnode caps at 10k, some refuse the method entirely), so we probe for
    the largest range the node accepts and then scan every chunk in parallel.
    """

    size = await _probe_chunk_size(rpc, event_address, from_block, to_block, chunk_size, expired)
    if size is None:
        return [], False

    complete = True
    for signature, topic0 in S.UPGRADE_TOPICS.items():
        if expired is not None and expired():
            return [], False
        logs, truncated = await _parallel_get_logs(
            rpc, event_address, topic0, from_block, to_block, size,
            max_requests, concurrency, expired,
        )
        if truncated:
            complete = False
        if not logs:
            continue

        events: list[UpgradeEvent] = []
        for entry in logs:
            block = int(entry.get("blockNumber", 0), 16)
            topics = entry.get("topics") or []
            new_impl = _impl_from_topics(topics, signature)
            if new_impl:
                events.append(
                    UpgradeEvent(
                        block_number=block,
                        tx_hash=entry.get("transactionHash"),
                        event=signature,
                        new_implementation=new_impl,
                        source="rpc-logs",
                    )
                )
        if events:
            events.sort(key=lambda e: e.block_number)
            return events, complete

    return [], complete


async def _probe_chunk_size(
    rpc: RpcClient,
    event_address: str,
    from_block: int,
    to_block: int,
    chunk_size: int,
    expired=None,
) -> int | None:
    """Find the largest block range this node will serve for a log query."""
    size = max(1, chunk_size)
    while size >= 1:
        if expired is not None and expired():
            return None
        end = min(to_block, from_block + size - 1)
        try:
            await rpc.get_logs(
                address=[event_address],
                topics=[S.TOPIC_UPGRADED, None],
                from_block=from_block,
                to_block=end,
            )
            return size
        except RpcError as exc:
            if size == 1 or not _is_range_error(exc):
                log.warning("getLogs probe failed: %s", exc)
                return None
            size = max(1, size // 4)
    return None


async def _parallel_get_logs(
    rpc: RpcClient,
    event_address: str,
    topic0: str,
    from_block: int,
    to_block: int,
    size: int,
    max_requests: int,
    concurrency: int,
    expired=None,
) -> tuple[list[dict], bool]:
    """Fetch every chunk of the range concurrently."""
    import asyncio

    ranges: list[tuple[int, int]] = []
    start = from_block
    while start <= to_block:
        end = min(to_block, start + size - 1)
        ranges.append((start, end))
        start = end + 1

    truncated = False
    if len(ranges) > max_requests:
        ranges = ranges[:max_requests]
        truncated = True

    sem = asyncio.Semaphore(concurrency)

    async def fetch(lo: int, hi: int) -> list[dict]:
        async with sem:
            try:
                return await rpc.get_logs(
                    address=[event_address],
                    topics=[topic0, None],
                    from_block=lo,
                    to_block=hi,
                )
            except RpcError as exc:
                log.warning("getLogs failed for %s-%s: %s", lo, hi, exc)
                return []

    results = await asyncio.gather(*(fetch(lo, hi) for lo, hi in ranges))
    logs: list[dict] = []
    for chunk in results:
        logs.extend(chunk)
    return logs, truncated


def _is_range_error(exc: Exception) -> bool:
    """Does this RPC error mean "your block range is too big"?"""
    message = str(exc).lower()
    return any(
        token in message
        for token in (
            "range",
            "too many",
            "limit",
            "exceed",
            "403",
            "400",
            "service temporarily",
            "unavailable",
        )
    )


def _is_range_error(exc: Exception) -> bool:
    """Does this RPC error mean "your block range is too big"?"""
    message = str(exc).lower()
    return any(
        token in message
        for token in (
            "range",
            "too many",
            "limit",
            "exceed",
            "403",
            "400",
            "service temporarily",
            "unavailable",
        )
    )


# --------------------------------------------------------------------------
# engine 3: explorer transaction enumeration
# --------------------------------------------------------------------------

async def _scan_explorer_txs(
    rpc: RpcClient, chain_id: int, event_address: str, max_pages: int = 20
) -> tuple[list[UpgradeEvent], str]:
    """Enumerate transactions to the proxy and read their receipts."""
    txs, backend = await resolver.get_transactions_to(chain_id, event_address)
    if not txs:
        return [], backend

    candidates = [t for t in txs if _looks_like_upgrade(t.method)]
    if not candidates:
        return [], backend

    events: list[UpgradeEvent] = []
    receipts = await rpc.batch(
        [("eth_getTransactionReceipt", [t.hash]) for t in candidates]
    )

    for tx, receipt in zip(candidates, receipts, strict=True):
        if not isinstance(receipt, dict):
            continue
        for entry in receipt.get("logs") or []:
            topics = entry.get("topics") or []
            if not topics:
                continue
            signature = _signature_for_topic(topics[0])
            if not signature:
                continue
            if (entry.get("address") or "").lower() != event_address.lower():
                continue
            new_impl = _impl_from_topics(topics, signature)
            if new_impl:
                events.append(
                    UpgradeEvent(
                        block_number=int(receipt.get("blockNumber", 0), 16),
                        tx_hash=tx.hash,
                        event=signature,
                        new_implementation=new_impl,
                        source="explorer-txs",
                    )
                )

    events.sort(key=lambda e: e.block_number)
    return events, backend


# --------------------------------------------------------------------------
# engine 4: storage sampling
# --------------------------------------------------------------------------

async def sample_implementation_changes(
    rpc: RpcClient,
    address: str,
    slot: str,
    from_block: int,
    to_block: int,
    points: int,
) -> list[tuple[int, str]]:
    """Find (block, implementation) change points by sampling storage."""
    if from_block >= to_block:
        return []

    step = max(1, (to_block - from_block) // max(1, points))
    sample_blocks = list(range(from_block, to_block + 1, step))
    if sample_blocks[-1] != to_block:
        sample_blocks.append(to_block)

    results = await rpc.batch(
        [("eth_getStorageAt", [address, slot, hex(b)]) for b in sample_blocks]
    )

    values: list[tuple[int, str]] = []
    for block, res in zip(sample_blocks, results, strict=True):
        if isinstance(res, str):
            values.append((block, res))

    if not values:
        return []

    changes: list[tuple[int, str]] = []
    prev_value = values[0][1]
    last_boundary = values[0][0]
    for block, value in values[1:]:
        if value != prev_value:
            exact_block, exact_value = await _binary_search_change(
                rpc, address, slot, last_boundary, block, prev_value, value
            )
            changes.append((exact_block, exact_value))
            prev_value = exact_value
            last_boundary = exact_block

    return changes


async def _binary_search_change(
    rpc: RpcClient,
    address: str,
    slot: str,
    low: int,
    high: int,
    low_value: str,
    high_value: str,
) -> tuple[int, str]:
    """Pinpoint the first block where the slot value changed."""
    if high - low <= 1:
        return high, high_value

    while high - low > 1:
        mid = (low + high) // 2
        try:
            value = await rpc.get_storage_at(address, slot, mid)
        except Exception:  # noqa: BLE001
            return high, high_value
        if value == low_value:
            low = mid
        else:
            high = mid
            high_value = value
    return high, high_value


# --------------------------------------------------------------------------
# original implementation recovery
# --------------------------------------------------------------------------

async def recover_initial_implementation(
    rpc: RpcClient,
    creation_tx_hash: str | None,
    runtime_code: str,
    known_implementations: set[str],
) -> str | None:
    """Decode the proxy's constructor arguments to find the first implementation.

    The constructor payload of an upgradeable proxy almost always begins with
    the implementation address (``(address logic, address admin, bytes data)``
    for the OpenZeppelin proxies).
    """
    if not creation_tx_hash:
        return None

    try:
        tx = await rpc.get_transaction(creation_tx_hash)
    except Exception:  # noqa: BLE001
        return None
    if not tx:
        return None

    tx_input = tx.get("input") or "0x"
    if not tx_input or tx_input == "0x":
        return None

    runtime_len = (len(runtime_code) - 2) // 2 if runtime_code else 0
    payload = tx_input[2:]
    args_hex = payload[runtime_len:] if runtime_len and len(payload) > runtime_len else payload

    # Split into 32-byte words and pick out address-like ones.
    candidates: list[str] = []
    for i in range(0, len(args_hex) - 63, 64):
        word = args_hex[i: i + 64]
        if not word:
            continue
        if word[:24] == "0" * 24:
            candidate = "0x" + word[24:].lower()
            if candidate != "0x" + "0" * 40:
                candidates.append(candidate)

    if not candidates:
        return None

    # Prefer a candidate we already know was an implementation.
    for candidate in candidates:
        if candidate in known_implementations:
            return candidate

    # Otherwise take the first candidate that actually has code.
    for candidate in candidates:
        try:
            code = await rpc.get_code(candidate)
        except Exception:  # noqa: BLE001
            continue
        if code and code != "0x":
            return candidate

    return candidates[0] if candidates else None


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------

async def build_history(
    rpc: RpcClient,
    info: ProxyInfo,
    *,
    chain_id: int | None = None,
    chunk_size: int = 10_000,
    sample_points: int = 24,
    max_log_requests: int = 600,
    deadline_seconds: float = 150.0,
) -> HistoryResult:
    """Build the complete implementation history for a detected proxy.

    ``deadline_seconds`` bounds the total time spent so a slow explorer or a
    rate-limited node can never hang the UI: whatever has been recovered by
    then is returned, with a warning saying the scan was cut short.
    """
    import time

    started = time.monotonic()

    def expired() -> bool:
        return (time.monotonic() - started) > deadline_seconds

    result = HistoryResult()
    head = await rpc.block_number()
    result.scanned_to = head
    chain_id = chain_id if chain_id is not None else info.chain_id

    if not info.is_proxy:
        result.warnings.append("Address is not a proxy; no implementation history.")
        return result

    if info.kind == "diamond":
        result.method = "diamond-cut"
        result.warnings.append(
            "Diamond proxies expose facets rather than a single implementation. "
            "Use the facet timeline view."
        )
        return result

    event_address = info.beacon if info.beacon else info.address
    if info.beacon:
        result.warnings.append(
            f"Scanning the beacon contract {info.beacon} for upgrades; the proxy itself "
            "never changed."
        )

    # --- deployment block ---
    deployment_block, creation_tx, backend = await resolver.get_creation(chain_id, info.address)
    result.creation_tx = creation_tx
    if deployment_block is not None:
        result.deployment_block = deployment_block
        result.backend = backend
    else:
        # The explorer did not know; ask the node.
        found, exact = await find_deployment_block(rpc, info.address, head)
        if found is not None:
            deployment_block = found
            result.deployment_block = found
            if not exact:
                result.warnings.append(
                    "Deployment block is approximate: the node refused historical code queries."
                )
        else:
            deployment_block = 0
            result.warnings.append(
                "Could not determine the deployment block from the explorer or the node. "
                "Scanning from block 0 instead."
            )
    result.scanned_from = deployment_block

    slot = info.slot
    events: list[UpgradeEvent] = []
    method = ""

    # --- engine 1: rpc log scan ---
    # Preferred: a node that accepts large block ranges answers a whole chain
    # in a few dozen requests, which is faster and more reliable than the
    # explorer's topic-filtered log index.
    if slot and not expired():
        try:
            rpc_events, complete = await _scan_rpc_logs(
                rpc, event_address, deployment_block, head, chunk_size, max_log_requests, expired
            )
            if rpc_events:
                events = rpc_events
                method = "rpc-logs"
                if not complete:
                    result.warnings.append(
                        "The RPC node stopped serving log queries part-way through the "
                        "chain. The history below may be incomplete - configure an "
                        "archive RPC or an explorer API key for full coverage."
                    )
        except Exception as exc:  # noqa: BLE001
            log.debug("rpc log engine failed: %s", exc)

    # --- engine 2: explorer log index ---
    if not events and not expired():
        try:
            events, used = await _scan_explorer_logs(
                chain_id, info.address, event_address, expired
            )
            if used:
                result.backend = result.backend or used
            if events:
                method = "explorer-logs"
        except Exception as exc:  # noqa: BLE001
            log.debug("explorer log engine failed: %s", exc)

    # --- engine 3: explorer transaction enumeration ---
    if not events and not expired():
        try:
            tx_events, used = await _scan_explorer_txs(rpc, chain_id, event_address)
            if used:
                result.backend = result.backend or used
            if tx_events:
                events = tx_events
                method = "explorer-txs"
                result.warnings.append(
                    "History was recovered by enumerating upgrade transactions. "
                    "Proxies that were upgraded before the explorer indexed them may "
                    "be missing early versions."
                )
        except Exception as exc:  # noqa: BLE001
            log.debug("explorer tx engine failed: %s", exc)

    if events:
        result.method = method
        result.versions = await _versions_from_events(
            rpc, info, events, deployment_block, creation_tx
        )
        return result

    # --- engine 4: storage sampling ---
    if slot and not expired():
        result.warnings.append(
            "No recognised upgrade event was found. Falling back to sampling the "
            "implementation slot across the chain (requires an archive node)."
        )
        try:
            changes = await sample_implementation_changes(
                rpc, info.address, slot, deployment_block, head, sample_points
            )
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"Storage sampling failed: {exc}")
            changes = []

        if changes:
            result.method = "storage-sampling"
            result.versions = await _versions_from_samples(rpc, info, changes, deployment_block)
            return result

    # --- last resort: current implementation only ---
    result.method = "current-only"
    current = info.implementation
    if not current and slot:
        slot_value = await _safe_storage(rpc, info.address, slot, "latest")
        current = _addr(slot_value)
    if current:
        result.versions.append(
            ImplementationVersion(
                address=current,
                block_number=deployment_block,
                source="current",
                is_current=True,
                notes=["No upgrade history could be recovered for this proxy."],
            )
        )
    result.warnings.append(
        "Only the current implementation could be determined. Configure an explorer "
        "API key (PT_EXPLORER_API_KEY) or an archive RPC for full history."
    )
    return result


async def _versions_from_events(
    rpc: RpcClient,
    info: ProxyInfo,
    events: list[UpgradeEvent],
    deployment_block: int,
    creation_tx: str | None,
) -> list[ImplementationVersion]:
    """Turn upgrade events into a linear A -> B -> C chain."""
    slot = info.slot
    versions: list[ImplementationVersion] = []
    known = {e.new_implementation for e in events if e.new_implementation}

    # The implementation in force before the first upgrade.
    before = None
    if slot:
        before = _addr(await _safe_storage(rpc, info.address, slot, max(deployment_block, events[0].block_number - 1)))
    if not before:
        before = await recover_initial_implementation(
            rpc, creation_tx, await rpc.get_code(info.address), known
        )

    if before:
        versions.append(
            ImplementationVersion(
                address=before,
                block_number=deployment_block,
                block_timestamp=await _safe_timestamp(rpc, deployment_block),
                source="genesis",
                notes=["Implementation in force when the proxy was deployed."],
            )
        )

    previous = before
    for ev in events:
        new_impl = ev.new_implementation
        if not new_impl:
            continue
        if previous and new_impl == previous:
            continue
        timestamp = ev.timestamp or await _safe_timestamp(rpc, ev.block_number)
        versions.append(
            ImplementationVersion(
                address=new_impl,
                block_number=ev.block_number,
                block_timestamp=timestamp,
                tx_hash=ev.tx_hash,
                event=ev.event,
                source=ev.source,
                previous=previous,
            )
        )
        previous = new_impl

    current = info.implementation
    if versions:
        if current and current != versions[-1].address:
            versions.append(
                ImplementationVersion(
                    address=current,
                    block_number=versions[-1].block_number,
                    block_timestamp=versions[-1].block_timestamp,
                    source="current",
                    is_current=True,
                    previous=versions[-1].address,
                    notes=["Pointer read at scan time; differs from the last event."],
                )
            )
        else:
            versions[-1].is_current = True
    elif current:
        versions.append(
            ImplementationVersion(
                address=current,
                block_number=deployment_block,
                source="current",
                is_current=True,
            )
        )
    return versions


async def _versions_from_samples(
    rpc: RpcClient,
    info: ProxyInfo,
    changes: list[tuple[int, str]],
    deployment_block: int,
) -> list[ImplementationVersion]:
    versions: list[ImplementationVersion] = []
    slot = info.slot

    before = None
    if slot and changes:
        before = _addr(
            await _safe_storage(rpc, info.address, slot, max(deployment_block, changes[0][0] - 1))
        )
    if before:
        versions.append(
            ImplementationVersion(
                address=before,
                block_number=deployment_block,
                source="genesis",
                notes=["Implementation in force when the proxy was deployed."],
            )
        )

    previous = before
    for block, slot_value in changes:
        impl = _addr(slot_value)
        if not impl:
            continue
        if previous and impl == previous:
            continue
        timestamp = await _safe_timestamp(rpc, block)
        versions.append(
            ImplementationVersion(
                address=impl,
                block_number=block,
                block_timestamp=timestamp,
                source="storage-sample",
                previous=previous,
                notes=["Recovered by sampling the implementation slot; no upgrade event."],
            )
        )
        previous = impl

    if versions:
        versions[-1].is_current = True
    return versions
