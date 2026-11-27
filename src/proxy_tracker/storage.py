"""SQLite persistence: tracked proxies, their implementation history, watchlist."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .config import settings


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class ProxyRow(Base):
    __tablename__ = "proxies"
    __table_args__ = (
        UniqueConstraint("chain_id", "address", name="uq_proxy_chain_address"),
        Index("ix_proxy_chain", "chain_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chain_id: Mapped[int] = mapped_column(Integer, nullable=False)
    address: Mapped[str] = mapped_column(String(42), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), default="unknown")
    label: Mapped[str] = mapped_column(String(255), default="")
    implementation: Mapped[str | None] = mapped_column(String(42), nullable=True)
    admin: Mapped[str | None] = mapped_column(String(42), nullable=True)
    beacon: Mapped[str | None] = mapped_column(String(42), nullable=True)
    slot: Mapped[str | None] = mapped_column(String(66), nullable=True)
    is_upgradeable: Mapped[bool] = mapped_column(Boolean, default=False)
    code_size: Mapped[int] = mapped_column(Integer, default=0)
    deployment_block: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    last_method: Mapped[str] = mapped_column(String(32), default="")
    upgrade_count: Mapped[int] = mapped_column(Integer, default=0)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_scanned: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    versions: Mapped[list[VersionRow]] = relationship(
        back_populates="proxy", cascade="all, delete-orphan", order_by="VersionRow.block_number"
    )

    @property
    def key(self) -> str:
        return f"{self.chain_id}:{self.address}"


class VersionRow(Base):
    __tablename__ = "versions"
    __table_args__ = (Index("ix_version_proxy", "proxy_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proxy_id: Mapped[int] = mapped_column(ForeignKey("proxies.id", ondelete="CASCADE"))
    address: Mapped[str] = mapped_column(String(42), nullable=False)
    block_number: Mapped[int] = mapped_column(Integer, default=0)
    block_timestamp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    event: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="event")
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    previous: Mapped[str | None] = mapped_column(String(42), nullable=True)
    notes: Mapped[list] = mapped_column(JSON, default=list)

    proxy: Mapped[ProxyRow] = relationship(back_populates="versions")


class WatchRow(Base):
    __tablename__ = "watchlist"
    __table_args__ = (UniqueConstraint("chain_id", "address", name="uq_watch_chain_address"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chain_id: Mapped[int] = mapped_column(Integer, nullable=False)
    address: Mapped[str] = mapped_column(String(42), nullable=False)
    label: Mapped[str] = mapped_column(String(255), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    notify: Mapped[bool] = mapped_column(Boolean, default=False)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScanRow(Base):
    __tablename__ = "scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxies.id", ondelete="CASCADE"))
    chain_id: Mapped[int] = mapped_column(Integer, nullable=False)
    address: Mapped[str] = mapped_column(String(42), nullable=False)
    method: Mapped[str] = mapped_column(String(32), default="")
    upgrade_count: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# --------------------------------------------------------------------------
# Engine / session helpers
# --------------------------------------------------------------------------

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _ensure_sqlite_dir(settings.database_url)
        _engine = create_async_engine(settings.database_url, future=True)
    return _engine


def _ensure_sqlite_dir(url: str) -> None:
    """Create the parent directory of a SQLite database file if needed."""
    if not url.startswith("sqlite"):
        return
    path = url.split("///")[-1]
    if not path or path == ":memory:":
        return
    Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _sessionmaker


async def init_db() -> None:
    _ensure_sqlite_dir(settings.database_url)
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _sessionmaker = None


async def upsert_proxy(session: AsyncSession, data: dict[str, Any]) -> ProxyRow:
    chain_id = data["chain_id"]
    address = data["address"].lower()
    row = (
        await session.execute(
            select(ProxyRow).where(ProxyRow.chain_id == chain_id, ProxyRow.address == address)
        )
    ).scalar_one_or_none()

    if row is None:
        row = ProxyRow(chain_id=chain_id, address=address)
        session.add(row)

    for key, value in data.items():
        if key in {"chain_id", "address"}:
            continue
        if hasattr(row, key):
            setattr(row, key, value)
    row.last_scanned = utcnow()
    await session.flush()
    return row


async def replace_versions(
    session: AsyncSession, proxy_id: int, versions: list[dict[str, Any]]
) -> None:
    existing = (
        await session.execute(select(VersionRow).where(VersionRow.proxy_id == proxy_id))
    ).scalars().all()
    for row in existing:
        await session.delete(row)
    await session.flush()

    for v in versions:
        session.add(
            VersionRow(
                proxy_id=proxy_id,
                address=v["address"].lower(),
                block_number=v.get("block_number") or 0,
                block_timestamp=v.get("block_timestamp"),
                tx_hash=v.get("tx_hash"),
                event=v.get("event"),
                source=v.get("source", "event"),
                is_current=bool(v.get("is_current")),
                previous=(v.get("previous") or None),
                notes=v.get("notes") or [],
            )
        )
    await session.flush()
