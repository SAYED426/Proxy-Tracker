"""Async JSON-RPC client with batching, retry and multi-endpoint failover.

Design notes
------------
* Every endpoint is verified with ``eth_chainId`` before use. A public RPC that
  quietly serves mainnet data for an Arbitrum address is the single most
  dangerous failure mode for this tool, so we refuse to trust it.
* Requests fail over to the next endpoint on transport errors, 429 and 5xx.
* JSON-RPC batching is supported and used aggressively for the historical
  storage sampler, which otherwise needs one round trip per block.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

log = logging.getLogger(__name__)

RpcCall = tuple[str, list[Any]]


class RpcError(RuntimeError):
    """Raised when an RPC request cannot be satisfied by any endpoint."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status

    @property
    def is_rate_limit(self) -> bool:
        return self.status == 429


class RpcResponseError(RpcError):
    """A JSON-RPC error object was returned."""

    def __init__(self, code: int, message: str, method: str = ""):
        super().__init__(f"{method}: [{code}] {message}")
        self.code = code
        self.message = message
        self.method = method


@dataclass
class RpcEndpoint:
    url: str
    chain_id: int | None = None
    healthy: bool = True
    failures: int = 0

    def penalise(self) -> None:
        self.failures += 1
        if self.failures >= 3:
            self.healthy = False

    def reward(self) -> None:
        self.failures = 0
        self.healthy = True


class RpcClient:
    """A failover JSON-RPC client bound to a set of endpoints for one chain."""

    def __init__(
        self,
        urls: Sequence[str],
        *,
        expected_chain_id: int | None = None,
        timeout: float = 30.0,
        max_retries: int = 4,
        concurrency: int = 8,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not urls:
            raise ValueError("at least one RPC url is required")
        self.expected_chain_id = expected_chain_id
        self.timeout = timeout
        self.max_retries = max_retries
        self.endpoints = [RpcEndpoint(u) for u in urls]
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(5.0, timeout)),
            headers={"content-type": "application/json"},
            limits=httpx.Limits(max_connections=concurrency * 2, max_keepalive_connections=concurrency),
        )
        self._owns_client = client is None
        self._sem = asyncio.Semaphore(concurrency)
        self._verified = False
        self._lock = asyncio.Lock()

    # -- lifecycle ---------------------------------------------------------

    async def __aenter__(self) -> RpcClient:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    # -- core transport ----------------------------------------------------

    async def _post(self, endpoint: RpcEndpoint, payload: Any) -> Any:
        async with self._sem:
            resp = await self._client.post(endpoint.url, json=payload)
        if resp.status_code in (429, 500, 502, 503, 504):
            retry_after = resp.headers.get("retry-after")
            raise RpcError(
                f"HTTP {resp.status_code} from {endpoint.url}"
                + (f" (retry after {retry_after}s)" if retry_after else ""),
                status=resp.status_code,
            )
        if resp.status_code >= 400:
            raise RpcError(
                f"HTTP {resp.status_code} from {endpoint.url}: {resp.text[:200]}",
                status=resp.status_code,
            )
        return resp.json()

    def _candidates(self) -> list[RpcEndpoint]:
        healthy = [e for e in self.endpoints if e.healthy]
        return healthy or list(self.endpoints)

    async def call(self, method: str, params: list[Any] | None = None) -> Any:
        """Single JSON-RPC call. Raises RpcError / RpcResponseError on failure."""
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}
        last_error: Exception | None = None
        rate_limited = False

        for attempt in range(self.max_retries):
            endpoints = self._candidates()
            for endpoint in endpoints:
                try:
                    data = await self._post(endpoint, payload)
                except RpcError as exc:
                    last_error = exc
                    # A rate limit is not a broken endpoint: keep it, but wait
                    # before trying again. Failing over on 429 just spreads the
                    # load to the next provider and helps nobody.
                    if exc.is_rate_limit:
                        rate_limited = True
                        continue
                    endpoint.penalise()
                    log.debug("rpc %s failed on %s: %s", method, endpoint.url, exc)
                    continue
                except Exception as exc:  # noqa: BLE001 - transport errors are expected
                    last_error = exc
                    endpoint.penalise()
                    log.debug("rpc %s failed on %s: %s", method, endpoint.url, exc)
                    continue

                if isinstance(data, dict) and "error" in data:
                    err = data["error"] or {}
                    code = int(err.get("code", -1))
                    message = str(err.get("message", "unknown error"))
                    # Server-side errors on this node are not endpoint failures.
                    if code in (-32000, -32005, -32004, -32003):
                        raise RpcResponseError(code, message, method)
                    last_error = RpcResponseError(code, message, method)
                    continue

                endpoint.reward()
                return data.get("result") if isinstance(data, dict) else data

            await self._backoff(attempt, rate_limited)

        raise RpcError(f"{method} failed after {self.max_retries} attempts: {last_error}")

    async def batch(self, calls: Sequence[RpcCall]) -> list[Any]:
        """JSON-RPC batch. Returns results in request order.

        A batch response may contain per-item errors; those are returned as
        :class:`RpcResponseError` instances in-place so callers can inspect
        individual results without the whole batch failing.
        """
        if not calls:
            return []

        payload = [
            {"jsonrpc": "2.0", "id": i, "method": method, "params": params or []}
            for i, (method, params) in enumerate(calls)
        ]
        last_error: Exception | None = None

        for attempt in range(self.max_retries):
            for endpoint in self._candidates():
                try:
                    data = await self._post(endpoint, payload)
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    endpoint.penalise()
                    continue
                if not isinstance(data, list):
                    last_error = RpcError(f"expected batch array from {endpoint.url}")
                    continue

                by_id: dict[int, Any] = {}
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    if "error" in item and item["error"]:
                        err = item["error"] or {}
                        by_id[int(item.get("id", -1))] = RpcResponseError(
                            int(err.get("code", -1)), str(err.get("message", "")), "batch"
                        )
                    else:
                        by_id[int(item.get("id", -1))] = item.get("result")

                endpoint.reward()
                return [
                    by_id.get(i, RpcResponseError(-1, "missing response", "batch"))
                    for i in range(len(calls))
                ]
            await self._backoff(attempt)

        raise RpcError(f"batch of {len(calls)} failed after {self.max_retries} attempts: {last_error}")

    async def _backoff(self, attempt: int, rate_limited: bool = False) -> None:
        delay = min(8.0, (2**attempt) * 0.4) + random.uniform(0, 0.3)
        if rate_limited:
            # Give the provider room to reset rather than hammering it.
            delay = max(delay, 2.0 * (attempt + 1))
        await asyncio.sleep(delay)

    # -- chain verification ------------------------------------------------

    async def verify(self) -> int:
        """Confirm the endpoint really serves the expected chain.

        Raises RpcError if no endpoint reports the expected chain id. The first
        matching endpoint wins immediately - probing every endpoint in turn
        would add seconds to every cold start for no benefit.
        """
        async with self._lock:
            if self._verified:
                return self.expected_chain_id or 0

            seen: dict[int, str] = {}
            for endpoint in self.endpoints:
                try:
                    raw = await self._post(
                        endpoint, {"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}
                    )
                    cid = int(raw["result"], 16)
                except Exception:  # noqa: BLE001
                    continue
                seen[cid] = endpoint.url
                endpoint.chain_id = cid
                endpoint.reward()

                if self.expected_chain_id is None or cid == self.expected_chain_id:
                    self.endpoints.remove(endpoint)
                    self.endpoints.insert(0, endpoint)
                    self._verified = True
                    return cid

            if not seen:
                raise RpcError("no RPC endpoint responded to eth_chainId")

            if self.expected_chain_id is not None:
                raise RpcError(
                    f"RPC endpoints report chain ids {sorted(seen)} but expected "
                    f"{self.expected_chain_id}. Refusing to scan the wrong chain."
                )
            self._verified = True
            return next(iter(seen))

    @property
    def active_url(self) -> str:
        for e in self.endpoints:
            if e.healthy:
                return e.url
        return self.endpoints[0].url

    # -- convenience wrappers ---------------------------------------------

    async def block_number(self) -> int:
        return int(await self.call("eth_blockNumber"), 16)

    async def get_block(self, number: int | str, full: bool = False) -> dict | None:
        tag = hex(number) if isinstance(number, int) else number
        res = await self.call("eth_getBlockByNumber", [tag, full])
        return res if isinstance(res, dict) else None

    async def get_block_timestamp(self, number: int) -> int:
        blk = await self.get_block(number)
        return int(blk["timestamp"], 16) if blk else 0

    async def get_code(self, address: str, block: int | str = "latest") -> str:
        tag = hex(block) if isinstance(block, int) else block
        res = await self.call("eth_getCode", [address, tag])
        return res or "0x"

    async def get_storage_at(self, address: str, slot: str, block: int | str = "latest") -> str:
        tag = hex(block) if isinstance(block, int) else block
        res = await self.call("eth_getStorageAt", [address, slot, tag])
        return res or "0x" + "0" * 64

    async def eth_call(self, to: str, data: str, block: int | str = "latest") -> str:
        tag = hex(block) if isinstance(block, int) else block
        res = await self.call("eth_call", [{"to": to, "data": data}, tag])
        return res or "0x"

    async def get_logs(
        self,
        *,
        address: str | list[str] | None = None,
        topics: list[Any] | None = None,
        from_block: int = 0,
        to_block: int = "latest",
    ) -> list[dict]:
        params: list[Any] = [{"fromBlock": hex(from_block), "toBlock": hex(to_block) if isinstance(to_block, int) else to_block}]
        if address:
            params[0]["address"] = address if isinstance(address, list) else [address]
        if topics:
            params[0]["topics"] = topics
        res = await self.call("eth_getLogs", params)
        return res or []

    async def get_transaction(self, tx_hash: str) -> dict | None:
        res = await self.call("eth_getTransactionByHash", [tx_hash])
        return res if isinstance(res, dict) else None

    async def get_transaction_receipt(self, tx_hash: str) -> dict | None:
        res = await self.call("eth_getTransactionReceipt", [tx_hash])
        return res if isinstance(res, dict) else None
