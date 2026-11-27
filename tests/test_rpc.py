"""Tests for the RPC client: batching, failover and chain verification."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from proxy_tracker.rpc import RpcClient, RpcError

URL_A = "https://rpc-a.example"
URL_B = "https://rpc-b.example"


@respx.mock
class TestRpcClient:
    @respx.post(URL_A)
    def test_simple_call(self, route):
        route.side_effect = lambda request: httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "0x10"})
        with RpcClient([URL_A], expected_chain_id=1) as rpc:
            assert rpc.call("eth_blockNumber") == "0x10"

    @respx.post(URL_A)
    def test_chain_verification(self, route):
        route.side_effect = lambda request: httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "0x1"})
        with RpcClient([URL_A], expected_chain_id=1) as rpc:
            assert rpc.verify() == 1

    @respx.post(URL_A)
    def test_wrong_chain_is_refused(self, route):
        route.side_effect = lambda request: httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "0x5"})
        with RpcClient([URL_A], expected_chain_id=1) as rpc, pytest.raises(
            RpcError, match="wrong chain"
        ):
            rpc.verify()

    @respx.post(URL_A)
    @respx.post(URL_B)
    def test_failover_to_second_endpoint(self, route):
        route[0].side_effect = httpx.ConnectError("boom")
        route[1].side_effect = lambda request: httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "0x2a"})
        with RpcClient([URL_A, URL_B], expected_chain_id=None, max_retries=1) as rpc:
            assert rpc.call("eth_blockNumber") == "0x2a"

    @respx.post(URL_A)
    def test_json_rpc_error_is_raised(self, route):
        route.side_effect = lambda request: httpx.Response(
            200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "nope"}}
        )
        with RpcClient([URL_A], max_retries=1) as rpc, pytest.raises(RpcError, match="nope"):
            rpc.call("eth_getLogs")

    @respx.post(URL_A)
    def test_batch_preserves_order(self, route):
        def handler(request):
            payload = request.content.decode()
            calls = json.loads(payload)
            return httpx.Response(
                200,
                json=[
                    {"jsonrpc": "2.0", "id": c["id"], "result": f"0x{c['id']:x}"}
                    for c in calls
                ],
            )

        route.side_effect = handler
        with RpcClient([URL_A], max_retries=1) as rpc:
            results = rpc.batch([("eth_getCode", ["a"]), ("eth_getCode", ["b"]), ("eth_getCode", ["c"])])
        assert results == ["0x0", "0x1", "0x2"]

    @respx.post(URL_A)
    def test_batch_reports_per_item_errors(self, route):
        def handler(request):
            calls = json.loads(request.content.decode())
            return httpx.Response(
                200,
                json=[
                    {"jsonrpc": "2.0", "id": c["id"], "error": {"code": -1, "message": "bad"}}
                    if c["id"] == 1
                    else {"jsonrpc": "2.0", "id": c["id"], "result": "ok"}
                    for c in calls
                ],
            )

        route.side_effect = handler
        with RpcClient([URL_A], max_retries=1) as rpc:
            results = rpc.batch([("a", []), ("b", []), ("c", [])])
        assert results[0] == "ok"
        assert isinstance(results[1], Exception)
        assert results[2] == "ok"
