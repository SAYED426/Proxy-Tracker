"""Service layer: orchestrates detection, history, diffing and persistence."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from . import layout
from .chains import Chain, resolve_chain
from .config import settings
from .detection import ProxyInfo, detect_proxy
from .diffing import DiffResult, diff_implementations
from .explorer import fetch_verified_contract, resolver
from .history import HistoryResult, build_history
from .rpc import RpcClient
from .storage import (
    ProxyRow,
    ScanRow,
    WatchRow,
    get_sessionmaker,
    init_db,
    replace_versions,
    upsert_proxy,
    utcnow,
)

log = logging.getLogger(__name__)


@dataclass
class ProxyReport:
    chain_id: int
    address: str
    proxy: ProxyInfo
    history: HistoryResult
    warnings: list[str] = field(default_factory=list)
    scanned_at: str = ""

    @property
    def versions(self):
        return self.history.versions

    @property
    def current_implementation(self) -> str | None:
        for v in reversed(self.history.versions):
            if v.is_current:
                return v.address
        return self.proxy.implementation

    def to_dict(self) -> dict:
        return {
            "chain_id": self.chain_id,
            "address": self.address,
            "proxy": self.proxy.to_dict(),
            "history": self.history.to_dict(),
            "warnings": list(self.warnings),
            "scanned_at": self.scanned_at,
            "current_implementation": self.current_implementation,
        }


class RpcPool:
    """Creates and caches RPC clients per chain."""

    def __init__(self) -> None:
        self._clients: dict[int, RpcClient] = {}

    def get(self, chain_id: int) -> RpcClient:
        client = self._clients.get(chain_id)
        if client is None:
            urls = settings.chain_rpc_urls(chain_id)
            if not urls:
                raise RuntimeError(
                    f"No RPC endpoint configured for chain {chain_id}. "
                    f"Set PT_RPC_URLS='{{\"{chain_id}\": \"https://...\"}}'."
                )
            client = RpcClient(
                urls,
                expected_chain_id=chain_id,
                timeout=settings.rpc_timeout,
                max_retries=settings.rpc_max_retries,
                concurrency=settings.rpc_concurrency,
            )
            self._clients[chain_id] = client
        return client

    async def close(self) -> None:
        for client in self._clients.values():
            await client.close()
        self._clients.clear()


pool = RpcPool()


async def scan_proxy(
    chain: Chain | str | int,
    address: str,
    *,
    persist: bool = True,
    use_cache: bool = True,
    refresh: bool = False,
) -> ProxyReport:
    """Detect a proxy and reconstruct its full implementation history."""
    chain_obj = resolve_chain(chain) if not isinstance(chain, Chain) else chain
    address = address.strip().lower()

    rpc = pool.get(chain_obj.id)
    await rpc.verify()

    if use_cache and not refresh and persist:
        cached = await _load_cached(chain_obj.id, address)
        if cached is not None:
            return cached

    proxy = await detect_proxy(rpc, address, chain_obj.id)

    # A Transparent-style proxy may keep its admin in its own storage, leaving
    # the EIP-1967 admin slot empty and admin() gated behind ifAdmin. The
    # constructor arguments usually name it.
    if proxy.admin is None and proxy.kind == "eip1967_transparent":
        admin = await _admin_from_constructor(chain_obj.id, address)
        if admin:
            proxy.admin = admin
            proxy.notes.append(
                f"Admin recovered from the proxy's constructor arguments ({admin})."
            )

    history = await build_history(
        rpc,
        proxy,
        chain_id=chain_obj.id,
        chunk_size=settings.log_chunk_size,
        sample_points=settings.history_sample_points,
        max_log_requests=settings.max_log_requests,
    )

    report = ProxyReport(
        chain_id=chain_obj.id,
        address=address,
        proxy=proxy,
        history=history,
        warnings=list(proxy.notes) + list(history.warnings),
        scanned_at=utcnow().isoformat(),
    )

    if persist:
        await _persist(report)
    return report


async def _admin_from_constructor(chain_id: int, address: str) -> str | None:
    """Look for an address constructor argument literally named 'admin'."""
    try:
        contract, _ = await resolver.get_contract(chain_id, address)
    except Exception:  # noqa: BLE001
        return None
    if contract is None:
        return None
    return contract.constructor_address_arg("admin", "admin_", "_admin", "proxyadmin")


async def _persist(report: ProxyReport) -> None:
    await init_db()
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        proxy_row = await upsert_proxy(
            session,
            {
                "chain_id": report.chain_id,
                "address": report.address,
                "kind": report.proxy.kind,
                "label": report.proxy.label,
                "implementation": report.proxy.implementation,
                "admin": report.proxy.admin,
                "beacon": report.proxy.beacon,
                "slot": report.proxy.slot,
                "is_upgradeable": report.proxy.is_upgradeable,
                "code_size": report.proxy.code_size,
                "deployment_block": report.history.deployment_block,
                "notes": report.proxy.notes,
                "last_method": report.history.method,
                "upgrade_count": report.history.upgrade_count,
            },
        )
        await replace_versions(
            session,
            proxy_row.id,
            [v.to_dict() for v in report.history.versions],
        )
        session.add(
            ScanRow(
                proxy_id=proxy_row.id,
                chain_id=report.chain_id,
                address=report.address,
                method=report.history.method,
                upgrade_count=report.history.upgrade_count,
                ok=True,
                finished_at=utcnow(),
            )
        )
        await session.commit()


async def _load_cached(chain_id: int, address: str) -> ProxyReport | None:
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    try:
        sessionmaker = get_sessionmaker()
        async with sessionmaker() as session:
            row = (
                await session.execute(
                    select(ProxyRow)
                    .options(selectinload(ProxyRow.versions))
                    .where(
                        ProxyRow.chain_id == chain_id, ProxyRow.address == address
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                return None

            from .history import ImplementationVersion

            versions = [
                ImplementationVersion(
                    address=v.address,
                    block_number=v.block_number,
                    block_timestamp=v.block_timestamp,
                    tx_hash=v.tx_hash,
                    event=v.event,
                    source=v.source,
                    is_current=v.is_current,
                    previous=v.previous,
                    notes=list(v.notes or []),
                )
                for v in sorted(row.versions, key=lambda v: v.block_number)
            ]

            proxy = ProxyInfo(
                address=row.address,
                chain_id=row.chain_id,
                kind=row.kind,
                label=row.label,
                slot=row.slot,
                implementation=row.implementation,
                admin=row.admin,
                beacon=row.beacon,
                is_upgradeable=row.is_upgradeable,
                code_size=row.code_size,
                notes=list(row.notes or []),
            )
            history = HistoryResult(
                versions=versions,
                method=row.last_method or "cached",
                deployment_block=row.deployment_block,
            )
            return ProxyReport(
                chain_id=row.chain_id,
                address=row.address,
                proxy=proxy,
                history=history,
                warnings=list(row.notes or []),
                scanned_at=row.last_scanned.isoformat() if row.last_scanned else "",
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("cache read failed: %s", exc)
        return None


async def diff_versions(
    chain_id: int,
    before_address: str,
    after_address: str,
    *,
    fetch_abi: bool = True,
    fetch_layout: bool = True,
) -> DiffResult:
    """Diff two implementation contracts, pulling ABIs when available."""
    rpc = pool.get(chain_id)
    await rpc.verify()

    before_abi = after_abi = None
    before_name = after_name = None
    before_source = after_source = None
    before_payload = after_payload = None

    if fetch_abi:
        before_res = await fetch_verified_contract(chain_id, before_address)
        after_res = await fetch_verified_contract(chain_id, after_address)
        if before_res.contract:
            before_abi = before_res.contract.abi
            before_name = before_res.contract.name
            before_source = before_res.contract.source_code
            before_payload = before_res.contract.source_payload
        if after_res.contract:
            after_abi = after_res.contract.abi
            after_name = after_res.contract.name
            after_source = after_res.contract.source_code
            after_payload = after_res.contract.source_payload

    result = await diff_implementations(
        rpc,
        before_address,
        after_address,
        before_abi=before_abi,
        after_abi=after_abi,
        before_name=before_name,
        after_name=after_name,
        before_source=before_source,
        after_source=after_source,
    )

    if fetch_layout:
        await _attach_layout_diff(result, chain_id, before_payload, after_payload)

    return result


async def _attach_layout_diff(
    result: DiffResult,
    chain_id: int,
    before_payload: dict | None,
    after_payload: dict | None,
) -> None:
    """Compare the two implementations' storage layouts, if we can build them.

    This needs Foundry and the verified source of both contracts, so it is
    best effort: a failure leaves ``storage_changed`` false and adds a note
    explaining that the comparison was not possible.
    """
    if not before_payload or not after_payload:
        result.warnings.append(
            "Storage layout comparison needs the verified source of both "
            "implementations; at least one is not available."
        )
        return

    if not layout.forge_available():
        result.warnings.append(
            "Storage layout comparison needs Foundry (forge) on PATH; it was not found."
        )
        return

    before_layout = await _layout_for(chain_id, before_payload)
    after_layout = await _layout_for(chain_id, after_payload)

    if before_layout is None or after_layout is None:
        result.warnings.append(
            "Could not build one of the implementations to read its storage layout. "
            "The source may not compile with the pinned compiler."
        )
        return

    diff = layout.diff_layouts(before_layout, after_layout)
    result.storage_layout = {
        "before": before_layout.to_dict(),
        "after": after_layout.to_dict(),
        "diff": diff.to_dict(),
    }
    result.storage_changed = not diff.is_empty
    if diff.is_breaking:
        result.risk_notes.append(
            f"Storage layout changed in a breaking way: {len(diff.removed)} variable(s) "
            f"removed, {len(diff.moved)} moved, {len(diff.retyped)} retyped. Existing "
            "storage in the proxy would be reinterpreted."
        )
    elif not diff.is_empty:
        result.risk_notes.append(
            f"Storage layout changed: {len(diff.added)} variable(s) added. Additions at "
            "the end of the layout are safe; anything else is not."
        )


_layout_cache: dict[tuple[int, str], Any] = {}


async def _layout_for(chain_id: int, payload: dict):
    """Storage layout for one implementation, cached per process."""
    address = str(payload.get("address", "")).lower()
    key = (chain_id, address)
    if key in _layout_cache:
        return _layout_cache[key]

    result = await layout.fetch_storage_layout(payload, address)
    _layout_cache[key] = result
    return result


# --------------------------------------------------------------------------
# Watchlist
# --------------------------------------------------------------------------

async def list_watchlist() -> list[dict[str, Any]]:
    from sqlalchemy import select

    await init_db()
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        rows = (await session.execute(select(WatchRow).order_by(WatchRow.added_at.desc()))).scalars().all()
        return [
            {
                "id": r.id,
                "chain_id": r.chain_id,
                "address": r.address,
                "label": r.label,
                "note": r.note,
                "notify": r.notify,
                "added_at": r.added_at.isoformat() if r.added_at else None,
            }
            for r in rows
        ]


async def add_to_watchlist(chain_id: int, address: str, label: str = "", note: str = "") -> bool:
    from sqlalchemy import select

    await init_db()
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        existing = (
            await session.execute(
                select(WatchRow).where(
                    WatchRow.chain_id == chain_id, WatchRow.address == address.lower()
                )
            )
        ).scalar_one_or_none()
        if existing:
            existing.label = label or existing.label
            existing.note = note or existing.note
            await session.commit()
            return False
        session.add(WatchRow(chain_id=chain_id, address=address.lower(), label=label, note=note))
        await session.commit()
        return True


async def remove_from_watchlist(chain_id: int, address: str) -> bool:
    from sqlalchemy import select

    await init_db()
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        row = (
            await session.execute(
                select(WatchRow).where(
                    WatchRow.chain_id == chain_id, WatchRow.address == address.lower()
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return False
        await session.delete(row)
        await session.commit()
        return True


async def list_tracked_proxies() -> list[dict[str, Any]]:
    from sqlalchemy import select

    await init_db()
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        rows = (
            await session.execute(select(ProxyRow).order_by(ProxyRow.last_scanned.desc()))
        ).scalars().all()
        return [
            {
                "chain_id": r.chain_id,
                "address": r.address,
                "kind": r.kind,
                "label": r.label,
                "implementation": r.implementation,
                "is_upgradeable": r.is_upgradeable,
                "upgrade_count": r.upgrade_count,
                "last_scanned": r.last_scanned.isoformat() if r.last_scanned else None,
            }
            for r in rows
        ]
