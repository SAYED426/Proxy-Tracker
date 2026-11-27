"""Unit tests for the pure logic: slots, hashing, selectors, ABI diffing."""

from __future__ import annotations

import pytest

from proxy_tracker import slots as S
from proxy_tracker.chains import CHAINS, resolve_chain
from proxy_tracker.detection import (
    _addr_from_slot,
    _decode_address_result,
    extract_clone_implementation,
    extract_selectors,
    looks_like_clone,
)
from proxy_tracker.diffing import diff_abi, strip_metadata
from proxy_tracker.hashing import keccak_hex, keccak_text


class TestSlots:
    def test_eip1967_implementation_slot(self):
        # The canonical EIP-1967 implementation slot, widely hard-coded.
        assert S.EIP1967_IMPLEMENTATION_SLOT == (
            "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
        )

    def test_eip1967_admin_slot(self):
        assert S.EIP1967_ADMIN_SLOT == (
            "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"
        )

    def test_eip1967_beacon_slot(self):
        assert S.EIP1967_BEACON_SLOT == (
            "0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50"
        )

    def test_eip1822_slot(self):
        assert S.EIP1822_PROXIABLE_SLOT == (
            "0xc5f16f0fcc639fa48a6947836d9850f504798523bf8c9a3a87d5876cf622bcf7"
        )

    def test_zeppelinos_slot(self):
        assert S.ZEPPELINOS_IMPLEMENTATION_SLOT == (
            "0x7050c9e0f4ca769c69bd3a8ef740bc37934f8e2c036e5a723fd8ee048ed3f8c3"
        )

    def test_upgraded_topic(self):
        assert S.TOPIC_UPGRADED == (
            "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b"
        )

    def test_selectors(self):
        # Selector values are computed from the signatures at import time.
        assert S.SEL_UPGRADE_TO == "0x3659cfe6"           # upgradeTo(address)
        assert S.SEL_UPGRADE_TO_AND_CALL == "0x4f1ef286"  # upgradeToAndCall(address,bytes)
        assert S.SEL_CHANGE_ADMIN == "0x8f283970"         # changeAdmin(address)
        assert S.SEL_ADMIN == "0xf851a440"                # admin()
        assert S.SEL_IMPLEMENTATION == "0x5c60da1b"       # implementation()
        assert S.SEL_PROXY_TYPE == "0x4555d5c9"           # proxyType()
        assert S.SEL_INTERFACE_ID == "0x52d1902d"          # proxiableUUID()


class TestHashing:
    def test_keccak_known_vector(self):
        # keccak256("") - the canonical empty-input hash.
        assert keccak_hex(b"") == (
            "0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
        )

    def test_keccak_text(self):
        assert keccak_text("abc").hex() == (
            "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"
        )


class TestSlotDecoding:
    def test_reads_low_20_bytes(self):
        slot = "0x" + "0" * 24 + "728a138a4823392c2efa55e028d434f526fe03cf"
        assert _addr_from_slot(slot) == "0x728a138a4823392c2efa55e028d434f526fe03cf"

    def test_zero_slot_is_none(self):
        assert _addr_from_slot("0x" + "0" * 64) is None
        assert _addr_from_slot("") is None

    def test_decode_address_result(self):
        result = "0x" + "0" * 24 + "2f39d218133afab8f2b819b1066c7e434ad94e9e"
        assert _decode_address_result(result) == "0x2f39d218133afab8f2b819b1066c7e434ad94e9e"

    def test_decode_address_result_rejects_garbage(self):
        assert _decode_address_result("0x") is None
        assert _decode_address_result("0x1234") is None


class TestClones:
    def test_standard_eip1167(self):
        # solc-compiled variant: 39 bytes.
        code = "0x36372b07" + "11" * 20 + "5af43d82803e903d91602b57fd5bf3"
        assert looks_like_clone(code)
        assert extract_clone_implementation(code) == "0x" + "11" * 20

    def test_canonical_eip1167(self):
        # The exact bytecode published in ERC-1167: 45 bytes.
        code = (
            "0x363d3d373d3d3d363d73"
            + "22" * 20
            + "5af43d82803e903d91602b57fd5bf3"
        )
        assert looks_like_clone(code)
        assert extract_clone_implementation(code) == "0x" + "22" * 20

    def test_solady_variant(self):
        prefix = "3d602d80600a3d3981f3363d3d373d3d3d363d73"
        code = "0x" + prefix + "22" * 20 + "5af43d82803e903d91602b57fd5bf3"
        assert looks_like_clone(code)
        assert extract_clone_implementation(code) == "0x" + "22" * 20

    def test_not_a_clone(self):
        assert not looks_like_clone("0x60806040526004361061")
        assert extract_clone_implementation("0x60806040526004361061") is None


class TestSelectorExtraction:
    def test_finds_dispatch_selectors(self):
        # A dispatcher that compares two selectors.
        code = "0x" + "63" + "5c60da1b" + "14" + "63" + "f851a440" + "14" + "00"
        found = extract_selectors(code)
        assert "0x5c60da1b" in found
        assert "0xf851a440" in found

    def test_ignores_push4_without_comparison(self):
        code = "0x" + "63" + "deadbeef" + "00"
        assert "0xdeadbeef" not in extract_selectors(code)


class TestMetadataStripping:
    def test_strips_cbor_trailer(self):
        # 0xa1 = CBOR map with 1 entry, then 2-byte length.
        meta = "a1647369706673582212" + "00" * 10
        body = "60016002"
        code = "0x" + body + meta + hex(len(meta) // 2)[2:].zfill(4)
        stripped, metadata = strip_metadata(code)
        assert stripped == "0x" + body
        assert metadata.startswith("0xa164")

    def test_leaves_plain_code_alone(self):
        code = "0x60016002"
        stripped, metadata = strip_metadata(code)
        assert stripped == code
        assert metadata == ""


class TestAbiDiff:
    def test_added_and_removed(self):
        before = [
            {"type": "function", "name": "foo", "inputs": [{"type": "uint256"}], "outputs": []},
            {"type": "function", "name": "bar", "inputs": [], "outputs": []},
        ]
        after = [
            {"type": "function", "name": "foo", "inputs": [{"type": "uint256"}], "outputs": []},
            {"type": "function", "name": "baz", "inputs": [], "outputs": []},
        ]
        diff = diff_abi(before, after)
        assert diff.added_functions == ["baz()"]
        assert diff.removed_functions == ["bar()"]
        assert diff.changed_functions == []

    def test_detects_mutability_change(self):
        before = [
            {
                "type": "function", "name": "foo", "inputs": [],
                "outputs": [], "stateMutability": "view",
            }
        ]
        after = [
            {
                "type": "function", "name": "foo", "inputs": [],
                "outputs": [], "stateMutability": "nonpayable",
            }
        ]
        diff = diff_abi(before, after)
        assert len(diff.changed_functions) == 1
        assert "view" in diff.changed_functions[0]["before"]
        assert "nonpayable" in diff.changed_functions[0]["after"]

    def test_event_diff(self):
        before = [{"type": "event", "name": "Ping", "inputs": [{"type": "address", "indexed": True}]}]
        after = [{"type": "event", "name": "Pong", "inputs": []}]
        diff = diff_abi(before, after)
        assert diff.added_events == ["Pong()"]
        assert diff.removed_events == ["Ping(address indexed)"]

    def test_none_abi_is_empty_diff(self):
        assert diff_abi(None, []).is_empty


class TestChains:
    def test_resolve_by_id(self):
        assert resolve_chain(1).slug == "ethereum"
        assert resolve_chain("1").slug == "ethereum"

    def test_resolve_by_slug(self):
        assert resolve_chain("arbitrum").id == 42161

    def test_resolve_by_name(self):
        assert resolve_chain("Ethereum").id == 1

    def test_unknown_chain_raises(self):
        with pytest.raises(KeyError):
            resolve_chain("not-a-chain")

    def test_every_chain_has_rpcs(self):
        for chain in CHAINS.values():
            assert chain.rpcs, f"{chain.name} has no RPC endpoints"
