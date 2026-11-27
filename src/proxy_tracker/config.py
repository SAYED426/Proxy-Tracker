"""Application settings.

Precedence: explicit kwargs > environment (.env) > built-in defaults.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PT_",
        env_file=(PROJECT_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- storage -----------------------------------------------------------
    # Kept in ./data so it never sits next to the source tree (a dev server
    # watching the project directory would reload on every database write).
    database_url: str = "sqlite+aiosqlite:///./data/proxy_tracker.db"

    # --- rpc ---------------------------------------------------------------
    # JSON object: {"1": "https://...", "42161": "https://..."}
    rpc_urls: dict[str, str] = Field(default_factory=dict)
    # Extra fallback URLs tried after the chain's built-in list.
    rpc_extra: dict[str, list[str]] = Field(default_factory=dict)
    rpc_timeout: float = 15.0
    rpc_max_retries: int = 3
    rpc_concurrency: int = 12
    # Prefer an archive-capable node for historical storage reads.
    rpc_require_archive: bool = False

    # --- explorers ---------------------------------------------------------
    # Etherscan-family API key (works for etherscan, polygonscan, arbiscan, ...)
    explorer_api_key: str = ""
    # Optional Blockscout instance base URL, e.g. https://base.blockscout.com/api
    blockscout_api: str = ""

    # --- scanning ----------------------------------------------------------
    # Starting block-range size for eth_getLogs. Nodes accept wildly different
    # ranges (Tenderly: 500k, publicnode: 10k, some: none), so the scanner
    # starts here and halves on refusal.
    log_chunk_size: int = 500_000
    max_blocks_per_request: int = 50_000
    # Hard cap on log requests per scan, so a bad range cannot run away.
    max_log_requests: int = 600
    # Depth of the historical-storage fallback sampler (number of sample points).
    history_sample_points: int = 24
    # Warn when a chain's public RPC is used and historical state may be pruned.
    assume_archive: bool = False

    # --- server ------------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8811
    log_level: str = "info"

    @field_validator("rpc_urls", "rpc_extra", mode="before")
    @classmethod
    def _coerce_json(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return {}
            return json.loads(v)
        return v

    def chain_rpc_urls(self, chain_id: int) -> list[str]:
        """Ordered candidate RPC URLs for a chain (custom first, then defaults)."""
        from .chains import get_chain

        urls: list[str] = []
        custom = self.rpc_urls.get(str(chain_id))
        if custom:
            urls.append(custom.rstrip("/"))
        urls.extend(self.rpc_extra.get(str(chain_id), []))
        chain = get_chain(chain_id)
        if chain:
            urls.extend(chain.rpcs)
        # de-duplicate, preserve order
        seen: set[str] = set()
        out: list[str] = []
        for u in urls:
            u = u.rstrip("/")
            if u and u not in seen:
                seen.add(u)
                out.append(u)
        return out


settings = Settings()
