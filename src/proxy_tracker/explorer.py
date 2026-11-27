"""Explorer backends.

Two independent backends are supported and can be used together:

**Blockscout** (keyless). Blockscout's legacy API exposes
``getcontractcreation`` (deployment block) and ``getsourcecode`` (verified ABI
and source), and its v2 API exposes the transactions involving an address.
This is the only reliable way to enumerate a proxy's history when the RPC
node caps ``eth_getLogs`` block ranges and prunes historical state.

**Etherscan V2** (one key covers every Etherscan-family chain). Adds
``txlist`` and the standard ``getsourcecode``.

Both backends are tried in order and the first one that answers wins.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import settings

log = logging.getLogger(__name__)

ETHERSCAN_V2 = "https://api.etherscan.io/v2/api"

# Public explorer instances are slow and rate-limited. Keep every request
# short so a scan degrades to the next engine instead of hanging the UI.
EXPLORER_TIMEOUT = 20.0

# Candidate Blockscout instances per chain, most reliable first.
#
# Coverage is uneven: the public API of some instances sits behind a bot
# check and answers 403 to anything that is not a browser. Those entries are
# kept because the block is not always applied, but the resolver skips a
# backend once it has proven blocked rather than retrying it.
#
# An Etherscan V2 key (PT_EXPLORER_API_KEY) covers every chain in one go and
# is the recommended way to get full coverage.
BLOCKSCOUT_HOSTS: dict[int, tuple[str, ...]] = {
    1: ("https://eth.blockscout.com",),
    10: ("https://optimism.blockscout.com",),
    8453: ("https://base.blockscout.com",),
    42161: ("https://arbitrum.blockscout.com",),
    137: ("https://polygon.blockscout.com",),
    100: ("https://gnosis.blockscout.com",),
    56: ("https://bsc.blockscout.com",),
    43114: ("https://avalanche.blockscout.com",),
    534352: ("https://scroll.blockscout.com",),
    324: ("https://zksync.blockscout.com",),
    59144: ("https://linea.blockscout.com",),
    143: ("https://monad.blockscout.com",),
    480: ("https://worldchain.blockscout.com",),
    130: ("https://unichain.blockscout.com",),
    57073: ("https://ink.blockscout.com",),
    81457: ("https://blast.blockscout.com",),
    5000: ("https://mantle.blockscout.com",),
    146: ("https://sonic.blockscout.com",),
    80094: ("https://berachain.blockscout.com",),
    42220: ("https://celo.blockscout.com",),
    252: ("https://fraxtal.blockscout.com",),
    204: ("https://opbnb.blockscout.com",),
    1868: ("https://soneium.blockscout.com",),
    98866: ("https://plume.blockscout.com",),
    33139: ("https://apechain.blockscout.com",),
}


@dataclass
class TxSummary:
    """A transaction touching an address."""

    hash: str
    block_number: int | None = None
    timestamp: int | None = None
    method: str | None = None
    to: str | None = None
    from_: str | None = None
    value: int | None = None


@dataclass
class VerifiedContract:
    address: str
    name: str | None = None
    abi: list | None = None
    source_code: str | None = None
    compiler_version: str | None = None
    optimization_used: bool | None = None
    proxy: str | None = None
    implementation: str | None = None
    verified: bool = False
    creation_block: int | None = None
    creation_tx: str | None = None
    decoded_constructor_args: list | None = None
    # The raw verifier payload, kept so the storage-layout extractor can
    # rebuild the source tree without a second round trip.
    source_payload: dict | None = None

    def constructor_address_arg(self, *names: str) -> str | None:
        """Find a constructor argument by name and return it as an address.

        Blockscout reports constructor arguments as ``[value, typeinfo]``
        pairs, where ``typeinfo`` carries the argument's name.
        """
        wanted = {n.lower() for n in names}
        for entry in self.decoded_constructor_args or []:
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            value, typeinfo = entry[0], entry[1]
            if not isinstance(value, str) or not value.startswith("0x") or len(value) != 42:
                continue
            name = ""
            if isinstance(typeinfo, dict):
                name = str(typeinfo.get("name", "")).lower()
            if name in wanted:
                return value.lower()
        return None

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "name": self.name,
            "abi": self.abi,
            "source_code": self.source_code,
            "compiler_version": self.compiler_version,
            "optimization_used": self.optimization_used,
            "proxy": self.proxy,
            "implementation": self.implementation,
            "verified": self.verified,
            "creation_block": self.creation_block,
            "creation_tx": self.creation_tx,
            "decoded_constructor_args": self.decoded_constructor_args,
        }


@dataclass
class ExplorerResult:
    contract: VerifiedContract | None = None
    warnings: list[str] = field(default_factory=list)
    backend: str = ""


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------

def parse_abi(raw: Any) -> list | None:
    if not raw:
        return None
    if isinstance(raw, list):
        return raw
    text = str(raw).strip()
    if not text or text.startswith("Contract source code not verified"):
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, list) else None


def _extract_source(entry: dict) -> str | None:
    source = entry.get("SourceCode") or ""
    if not source or source.startswith("Contract source code not verified"):
        return None
    if source.startswith("{"):
        try:
            parsed = json.loads(source)
            sources = parsed.get("sources", {})
            if not sources:
                return None
            return "\n\n".join(
                f"// ===== {name} =====\n{(content or {}).get('content', '')}"
                for name, content in sources.items()
            )
        except (json.JSONDecodeError, AttributeError):
            return source
    return source


# --------------------------------------------------------------------------
# Blockscout
# --------------------------------------------------------------------------

class BlockscoutExplorer:
    """Keyless explorer backend built on Blockscout."""

    name = "blockscout"

    def __init__(self, base_url: str, client: httpx.AsyncClient | None = None):
        self.base_url = base_url.rstrip("/")
        self._client = client
        self._owns = client is None
        # Set when the instance answers with a bot check (403) rather than a
        # real answer. The resolver then stops trying it.
        self.blocked = False

    def _note_status(self, status: int) -> None:
        if status in (403, 401, 429):
            self.blocked = True

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(EXPLORER_TIMEOUT, connect=8.0), follow_redirects=True
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns:
            await self._client.aclose()
            self._client = None

    async def get_creation(self, address: str) -> tuple[int | None, str | None]:
        """Find the block the contract was created in.

        Blockscout's v2 endpoint carries a ``creation_transaction``; the
        legacy ``getcontractcreation`` action is the fallback. The legacy API
        is aggressively rate-limited on the public instance, so v2 goes first.
        """
        client = await self._http()

        try:
            resp = await client.get(f"{self.base_url}/api/v2/smart-contracts/{address}")
            self._note_status(resp.status_code)
            if resp.status_code == 200:
                body = resp.json()
                ct = body.get("creation_transaction") or {}
                block = ct.get("block_number") or ct.get("blockNumber")
                tx = ct.get("hash") or ct.get("tx_hash")
                try:
                    block = int(block) if block is not None else None
                except (TypeError, ValueError):
                    block = None
                if block is not None:
                    return block, tx
        except Exception as exc:  # noqa: BLE001
            log.debug("blockscout v2 creation lookup failed: %s", exc)

        try:
            resp = await client.get(
                f"{self.base_url}/api",
                params={
                    "module": "contract",
                    "action": "getcontractcreation",
                    "contractaddresses": address,
                },
            )
            self._note_status(resp.status_code)
            if resp.status_code != 200:
                return None, None
            body = resp.json()
        except Exception as exc:  # noqa: BLE001
            log.debug("blockscout creation lookup failed: %s", exc)
            return None, None

        result = body.get("result")
        if isinstance(result, list) and result and isinstance(result[0], dict):
            entry = result[0]
            block = entry.get("blockNumber")
            tx = (
                entry.get("transactionHash")
                or entry.get("txHash")
                or entry.get("transaction_hash")
            )
            try:
                block = int(block) if block is not None else None
            except (TypeError, ValueError):
                block = None
            return block, tx
        return None, None

    async def get_contract(self, address: str) -> VerifiedContract | None:
        client = await self._http()

        # v2 first: it carries the ABI, the name, the compiler version and the
        # decoded constructor arguments, and it is not the rate-limited path.
        try:
            resp = await client.get(f"{self.base_url}/api/v2/smart-contracts/{address}")
            self._note_status(resp.status_code)
            if resp.status_code == 200:
                body = resp.json()
                abi = body.get("abi") if isinstance(body.get("abi"), list) else None
                source = body.get("source_code") or None
                if isinstance(source, str) and not source.strip():
                    source = None
                contract = VerifiedContract(
                    address=address.lower(),
                    name=body.get("name") or None,
                    abi=abi,
                    source_code=source,
                    compiler_version=body.get("compiler_version") or None,
                    optimization_used=body.get("optimization_enabled"),
                    verified=bool(body.get("is_verified")) and abi is not None,
                    decoded_constructor_args=(
                        body.get("decoded_constructor_args")
                        if isinstance(body.get("decoded_constructor_args"), list)
                        else None
                    ),
                    source_payload=body,
                )
                if contract.abi or contract.decoded_constructor_args:
                    creation_block, creation_tx = await self.get_creation(address)
                    contract.creation_block = creation_block
                    contract.creation_tx = creation_tx
                    return contract
        except Exception as exc:  # noqa: BLE001
            log.debug("blockscout v2 contract lookup failed: %s", exc)

        # Legacy fallback.
        try:
            resp = await client.get(
                f"{self.base_url}/api",
                params={"module": "contract", "action": "getsourcecode", "address": address},
            )
            if resp.status_code != 200:
                return None
            body = resp.json()
        except Exception as exc:  # noqa: BLE001
            log.debug("blockscout source lookup failed: %s", exc)
            return None

        result = body.get("result")
        if not isinstance(result, list) or not result:
            return None
        entry = result[0] or {}
        abi = parse_abi(entry.get("ABI"))
        source = _extract_source(entry)
        creation_block, creation_tx = await self.get_creation(address)
        return VerifiedContract(
            address=address.lower(),
            name=entry.get("ContractName") or None,
            abi=abi,
            source_code=source,
            compiler_version=entry.get("CompilerVersion") or None,
            optimization_used=(
                str(entry.get("OptimizationUsed")).lower() == "true"
                if entry.get("OptimizationUsed") is not None
                else None
            ),
            proxy=entry.get("Proxy") or None,
            implementation=entry.get("Implementation") or None,
            verified=bool(abi) and source is not None,
            creation_block=creation_block,
            creation_tx=creation_tx,
            decoded_constructor_args=await self._constructor_args(address),
        )

    async def _constructor_args(self, address: str) -> list | None:
        """Blockscout's v2 endpoint exposes decoded constructor arguments.

        These are how we recover the admin of a proxy that keeps it in its own
        storage (and therefore leaves the EIP-1967 admin slot empty).
        """
        client = await self._http()
        try:
            resp = await client.get(f"{self.base_url}/api/v2/smart-contracts/{address}")
            if resp.status_code != 200:
                return None
            body = resp.json()
        except Exception:  # noqa: BLE001
            return None
        args = body.get("decoded_constructor_args")
        return args if isinstance(args, list) else None

    async def get_transactions_to(
        self, address: str, *, max_pages: int = 40
    ) -> list[TxSummary]:
        """All transactions sent *to* an address, newest first.

        Blockscout's v2 endpoint returns 50 per page; we walk backwards through
        pages until we run out or hit ``max_pages``.
        """
        client = await self._http()
        txs: list[TxSummary] = []
        params: dict[str, Any] = {"filter": "to"}

        for _ in range(max_pages):
            try:
                resp = await client.get(
                    f"{self.base_url}/api/v2/addresses/{address}/transactions", params=params
                )
                body = resp.json()
            except Exception as exc:  # noqa: BLE001
                log.debug("blockscout tx list failed: %s", exc)
                break

            items = body.get("items") or []
            if not items:
                break
            for item in items:
                txs.append(_tx_from_v2(item))
            next_params = body.get("next_page_params")
            if not next_params:
                break
            params = {"filter": "to", **next_params}
        return txs

    async def get_logs_for_address(
        self, address: str, topic0: str, *, max_items: int = 500, timeout: float = 10.0
    ) -> list[dict]:
        """Event logs emitted by an address, optionally filtered by topic0.

        The topic-filtered path on public Blockscout instances is very slow
        (it can exceed 20s for a busy address), so it gets a short timeout and
        the scan falls back to the RPC engine when it does not answer.
        """
        client = await self._http()
        out: list[dict] = []
        params: dict[str, Any] = {"topic": topic0}

        for _ in range(20):
            try:
                resp = await client.get(
                    f"{self.base_url}/api/v2/addresses/{address}/logs",
                    params=params,
                    timeout=timeout,
                )
            except Exception as exc:  # noqa: BLE001
                log.debug("blockscout logs failed: %s", exc)
                break
            if resp.status_code != 200:
                log.debug("blockscout logs status %s", resp.status_code)
                break
            try:
                body = resp.json()
            except ValueError:
                log.debug("blockscout logs returned a non-JSON body")
                break
            items = body.get("items") or []
            out.extend(items)
            if len(out) >= max_items:
                break
            next_params = body.get("next_page_params")
            if not next_params:
                break
            params = {**next_params, "topic": next_params.get("topic", topic0)}
        return out


def _tx_from_v2(item: dict) -> TxSummary:
    block = item.get("block_number") or item.get("block")
    to = item.get("to")
    from_ = item.get("from")
    return TxSummary(
        hash=item.get("hash") or "",
        block_number=int(block) if block is not None else None,
        timestamp=_iso_to_epoch(item.get("timestamp")),
        method=item.get("method") or None,
        to=(to.get("hash") if isinstance(to, dict) else to),
        from_=(from_.get("hash") if isinstance(from_, dict) else from_),
        value=int(item["value"]) if isinstance(item.get("value"), int) else None,
    )


def _iso_to_epoch(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    from datetime import datetime

    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Etherscan V2
# --------------------------------------------------------------------------

class EtherscanExplorer:
    """Etherscan V2 backend. One key covers every supported chain."""

    name = "etherscan"

    def __init__(self, chain_id: int, api_key: str, client: httpx.AsyncClient | None = None):
        self.chain_id = chain_id
        self.api_key = api_key
        self._client = client
        self._owns = client is None

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(45.0, connect=10.0), follow_redirects=True
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns:
            await self._client.aclose()
            self._client = None

    async def _query(self, module: str, action: str, **params: Any) -> Any:
        client = await self._http()
        query = {
            "chainid": str(self.chain_id),
            "module": module,
            "action": action,
            "apikey": self.api_key,
            **params,
        }
        try:
            resp = await client.get(ETHERSCAN_V2, params=query)
            body = resp.json()
        except Exception as exc:  # noqa: BLE001
            log.debug("etherscan %s.%s failed: %s", module, action, exc)
            return None
        if body.get("status") not in ("1", 1):
            log.debug("etherscan %s.%s -> %s", module, action, str(body.get("message"))[:80])
            return None
        return body.get("result")

    async def get_creation(self, address: str) -> tuple[int | None, str | None]:
        result = await self._query(
            "contract", "getcontractcreation", contractaddresses=address
        )
        if isinstance(result, list) and result and isinstance(result[0], dict):
            entry = result[0]
            block = entry.get("blockNumber")
            try:
                block = int(block) if block is not None else None
            except (TypeError, ValueError):
                block = None
            return block, entry.get("transactionHash") or entry.get("txHash")
        return None, None

    async def get_contract(self, address: str) -> VerifiedContract | None:
        result = await self._query("contract", "getsourcecode", address=address)
        if not isinstance(result, list) or not result:
            return None
        entry = result[0] or {}
        abi = parse_abi(entry.get("ABI"))
        source = _extract_source(entry)
        creation_block, creation_tx = await self.get_creation(address)
        return VerifiedContract(
            address=address.lower(),
            name=entry.get("ContractName") or None,
            abi=abi,
            source_code=source,
            compiler_version=entry.get("CompilerVersion") or None,
            optimization_used=(
                str(entry.get("OptimizationUsed")).lower() == "true"
                if entry.get("OptimizationUsed") is not None
                else None
            ),
            proxy=entry.get("Proxy") or None,
            implementation=entry.get("Implementation") or None,
            verified=bool(abi) and source is not None,
            creation_block=creation_block,
            creation_tx=creation_tx,
        )

    async def get_transactions_to(
        self, address: str, *, max_pages: int = 40
    ) -> list[TxSummary]:
        txs: list[TxSummary] = []
        page = 1
        offset = 1000
        while page <= max_pages:
            result = await self._query(
                "account",
                "txlist",
                address=address,
                startblock=0,
                endblock=99999999,
                page=page,
                offset=offset,
                sort="asc",
            )
            if not isinstance(result, list) or not result:
                break
            for item in result:
                txs.append(
                    TxSummary(
                        hash=item.get("hash") or "",
                        block_number=int(item["blockNumber"]) if item.get("blockNumber") else None,
                        timestamp=int(item["timeStamp"]) if item.get("timeStamp") else None,
                        method=item.get("functionName") or None,
                        to=item.get("to"),
                        from_=item.get("from"),
                        value=int(item["value"]) if item.get("value") else None,
                    )
                )
            if len(result) < offset:
                break
            page += 1
        return txs

    async def get_logs_for_address(
        self, address: str, topic0: str, *, max_items: int = 500
    ) -> list[dict]:
        """Upgrade events for an address, using Etherscan's proxy module.

        ``module=proxy&action=eth_getLogs`` is server-side and unconstrained by
        block ranges, which is exactly what a full history scan needs.
        """
        result = await self._query(
            "proxy",
            "eth_getLogs",
            address=address,
            topic0=topic0,
            fromBlock=0,
            toBlock="latest",
        )
        if isinstance(result, list):
            return result[:max_items]

        # Some deployments only expose module=logs.
        result = await self._query(
            "logs",
            "getLogs",
            address=address,
            topic0=topic0,
            fromBlock=0,
            toBlock=99999999,
        )
        return result[:max_items] if isinstance(result, list) else []


# --------------------------------------------------------------------------
# Resolver
# --------------------------------------------------------------------------

class ExplorerResolver:
    """Picks a working explorer backend for a chain.

    Explorer APIs are flaky - public instances rate-limit, time out and return
    HTML error pages under load. Every lookup is therefore retried with
    backoff, and positive results are cached for the life of the resolver so a
    single scan does not ask the same question twice.
    """

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client
        self._owns = client is None
        self._cache: dict[tuple[str, int, str], Any] = {}

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(EXPLORER_TIMEOUT, connect=8.0), follow_redirects=True
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns:
            await self._client.aclose()
            self._client = None

    def _backends(self, chain_id: int) -> list[Any]:
        backends: list[Any] = []
        client = self._client
        for host in BLOCKSCOUT_HOSTS.get(chain_id, ()):
            backends.append(BlockscoutExplorer(host, client=client))
        if settings.explorer_api_key:
            backends.append(EtherscanExplorer(chain_id, settings.explorer_api_key, client=client))
        return backends

    def _usable(self, backends: list[Any]) -> list[Any]:
        """Drop backends that have proven blocked (bot check, rate limit)."""
        usable = []
        for backend in backends:
            if getattr(backend, "blocked", False):
                continue
            usable.append(backend)
        return usable or backends

    async def _retry(self, fn, *args, attempts: int = 3, accept=None):
        """Run ``fn(*args)`` with exponential backoff until it yields something useful.

        ``accept`` decides whether a result counts as success; by default any
        non-None result does.
        """
        import asyncio

        last: Exception | None = None
        for attempt in range(attempts):
            try:
                result = await fn(*args)
            except Exception as exc:  # noqa: BLE001
                last = exc
                result = None
            if result is not None and (accept is None or accept(result)):
                return result
            if attempt < attempts - 1:
                await asyncio.sleep(0.6 * (2**attempt))
        if last:
            log.debug("explorer call failed after %s attempts: %s", attempts, last)
        return None

    async def get_creation(self, chain_id: int, address: str) -> tuple[int | None, str | None, str]:
        key = ("creation", chain_id, address.lower())
        if key in self._cache:
            return self._cache[key]
        for backend in self._usable(self._backends(chain_id)):
            result = await self._retry(
                backend.get_creation, address, accept=lambda r: r and r[0] is not None
            )
            if result:
                self._cache[key] = (result[0], result[1], backend.name)
                return self._cache[key]
        self._cache[key] = (None, None, "")
        return (None, None, "")

    async def get_contract(self, chain_id: int, address: str) -> tuple[VerifiedContract | None, str]:
        key = ("contract", chain_id, address.lower())
        if key in self._cache:
            return self._cache[key]
        fallback: VerifiedContract | None = None
        fallback_backend = ""
        for backend in self._usable(self._backends(chain_id)):
            contract = await self._retry(backend.get_contract, address)
            if contract and contract.verified:
                self._cache[key] = (contract, backend.name)
                return self._cache[key]
            if contract and fallback is None:
                fallback, fallback_backend = contract, backend.name
        result = (fallback, fallback_backend)
        self._cache[key] = result
        return result

    async def get_transactions_to(self, chain_id: int, address: str) -> tuple[list[TxSummary], str]:
        key = ("txs", chain_id, address.lower())
        if key in self._cache:
            return self._cache[key]
        for backend in self._usable(self._backends(chain_id)):
            txs = await self._retry(backend.get_transactions_to, address, accept=bool)
            if txs:
                self._cache[key] = (txs, backend.name)
                return self._cache[key]
        self._cache[key] = ([], "")
        return ([], "")

    async def get_logs_for_address(
        self, chain_id: int, address: str, topic0: str
    ) -> tuple[list[dict], str]:
        key = ("logs", chain_id, f"{address.lower()}:{topic0}")
        if key in self._cache:
            return self._cache[key]
        for backend in self._usable(self._backends(chain_id)):
            logs = await self._retry(backend.get_logs_for_address, address, topic0, accept=bool)
            if logs:
                self._cache[key] = (logs, backend.name)
                return self._cache[key]
        self._cache[key] = ([], "")
        return ([], "")


resolver = ExplorerResolver()


async def fetch_verified_contract(chain_id: int, address: str) -> ExplorerResult:
    """Convenience wrapper used by the diff engine."""
    contract, backend = await resolver.get_contract(chain_id, address)
    warnings: list[str] = []
    if contract is None:
        warnings.append(
            "No explorer backend could verify this address. Configure "
            "PT_EXPLORER_API_KEY (Etherscan V2) for full coverage."
        )
    return ExplorerResult(contract=contract, warnings=warnings, backend=backend)
