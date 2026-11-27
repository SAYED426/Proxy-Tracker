"""Tests for the storage-layout extraction and comparison logic."""

from __future__ import annotations

from proxy_tracker.layout import (
    StorageLayout,
    _package_for,
    _remap_prefix,
    build_source_bundle,
    canonical_type,
    diff_layouts,
    merge_remappings,
)


def _layout(address: str, variables: dict[str, dict]) -> StorageLayout:
    return StorageLayout(address=address, contract_name="Pool", variables=variables)


class TestCanonicalType:
    def test_strips_ast_ids(self):
        types = {
            "t_struct(EModeCategory)12510_storage": {
                "label": "t_struct(EModeCategory)12510_storage",
                "encoding": "struct",
                "members": [
                    {"label": "eMode", "type": "t_uint16"},
                    {"label": "borrowCap", "type": "t_uint256"},
                ],
            },
            "t_uint16": {"label": "t_uint16", "encoding": "inplace"},
            "t_uint256": {"label": "t_uint256", "encoding": "inplace"},
        }
        resolved = canonical_type("t_struct(EModeCategory)12510_storage", types)
        assert resolved == "struct(eMode:t_uint16,borrowCap:t_uint256)"

    def test_two_identical_structs_resolve_the_same(self):
        """The whole point: AST ids must not make identical layouts differ."""
        def build(ast_id: int) -> dict:
            label = f"t_struct(EModeCategory){ast_id}_storage"
            return {
                label: {
                    "label": label,
                    "encoding": "struct",
                    "members": [{"label": "eMode", "type": "t_uint16"}],
                },
                "t_uint16": {"label": "t_uint16", "encoding": "inplace"},
            }

        a = canonical_type("t_struct(EModeCategory)12510_storage", build(12510))
        b = canonical_type("t_struct(EModeCategory)12737_storage", build(12737))
        assert a == b

    def test_mapping(self):
        types = {
            "t_mapping(t_address,t_uint256)": {
                "label": "t_mapping(t_address,t_uint256)",
                "encoding": "mapping",
                "key": "t_address",
                "value": "t_uint256",
            },
            "t_address": {"label": "t_address", "encoding": "inplace"},
            "t_uint256": {"label": "t_uint256", "encoding": "inplace"},
        }
        assert canonical_type("t_mapping(t_address,t_uint256)", types) == (
            "mapping(t_address,t_uint256)"
        )

    def test_unknown_type_falls_back_to_stripped_label(self):
        assert canonical_type("t_uint256", {}) == "t_uint256"

    def test_none(self):
        assert canonical_type(None, {}) is None


class TestDiffLayouts:
    def test_identical_layouts(self):
        variables = {
            "_reserves": {"slot": 5, "offset": 0, "type": "t_mapping(...)"},
            "_users": {"slot": 6, "offset": 0, "type": "t_mapping(...)"},
        }
        diff = diff_layouts(_layout("0xa", variables), _layout("0xb", variables))
        assert diff.is_empty
        assert diff.unchanged == 2
        assert not diff.is_breaking

    def test_removed_variable_is_breaking(self):
        before = {"_a": {"slot": 0, "offset": 0, "type": "t_uint256"}}
        after = {}
        diff = diff_layouts(_layout("0xa", before), _layout("0xb", after))
        assert diff.removed == ["_a"]
        assert diff.is_breaking

    def test_moved_variable_is_breaking(self):
        before = {"_a": {"slot": 0, "offset": 0, "type": "t_uint256"}}
        after = {"_a": {"slot": 3, "offset": 0, "type": "t_uint256"}}
        diff = diff_layouts(_layout("0xa", before), _layout("0xb", after))
        assert len(diff.moved) == 1
        assert diff.moved[0]["from_slot"] == 0
        assert diff.moved[0]["to_slot"] == 3
        assert diff.is_breaking

    def test_added_variable_is_not_breaking(self):
        before = {}
        after = {"_a": {"slot": 0, "offset": 0, "type": "t_uint256"}}
        diff = diff_layouts(_layout("0xa", before), _layout("0xb", after))
        assert diff.added == ["_a"]
        assert not diff.is_breaking

    def test_ast_id_only_difference_is_not_a_retype(self):
        before = {
            "_a": {
                "slot": 0,
                "offset": 0,
                "type": "t_struct(Foo)111_storage",
                "canonical_type": "struct(x:t_uint256)",
            }
        }
        after = {
            "_a": {
                "slot": 0,
                "offset": 0,
                "type": "t_struct(Foo)222_storage",
                "canonical_type": "struct(x:t_uint256)",
            }
        }
        diff = diff_layouts(_layout("0xa", before), _layout("0xb", after))
        assert diff.retyped == []
        assert diff.unchanged == 1

    def test_real_retype_is_detected(self):
        before = {"_a": {"slot": 0, "offset": 0, "type": "t_uint256", "canonical_type": "t_uint256"}}
        after = {"_a": {"slot": 0, "offset": 0, "type": "t_uint128", "canonical_type": "t_uint128"}}
        diff = diff_layouts(_layout("0xa", before), _layout("0xb", after))
        assert len(diff.retyped) == 1
        assert diff.is_breaking


class TestRemappings:
    def test_prefix_strips_context(self):
        assert _remap_prefix(":@openzeppelin/contracts/=src/") == "@openzeppelin/contracts"
        assert _remap_prefix("lib/aave-helpers/:aave-address-book/=src/") == "aave-address-book"
        assert _remap_prefix("openzeppelin-contracts/=lib/x/") == "openzeppelin-contracts"

    def test_installed_remapping_wins(self):
        verifier = [
            "openzeppelin-contracts/=lib/aave-helpers/lib/openzeppelin-contracts/",
            "forge-std/=lib/forge-std/src/",
        ]
        installed = {"openzeppelin-contracts": "openzeppelin-contracts/=lib/openzeppelin-contracts/"}
        merged = merge_remappings(verifier, installed)
        assert merged[0] == "openzeppelin-contracts/=lib/openzeppelin-contracts/"
        assert "openzeppelin-contracts/=lib/aave-helpers/lib/openzeppelin-contracts/" not in merged
        assert "forge-std/=lib/forge-std/src/" in merged

    def test_package_detection(self):
        assert _package_for("openzeppelin-contracts/contracts/token/ERC20/IERC20.sol") == (
            "openzeppelin-contracts"
        )
        assert _package_for("@openzeppelin/contracts/token/ERC20/IERC20.sol") == "@openzeppelin"
        assert _package_for("@openzeppelin/contracts-upgradeable/token/ERC20/IERC20.sol") == (
            "@openzeppelin/contracts-upgradeable"
        )
        assert _package_for("forge-std/Test.sol") == "forge-std"
        assert _package_for("some-unknown-lib/Foo.sol") is None


class TestSourceBundle:
    def test_paths_are_normalised(self):
        payload = {
            "file_path": "@aave/core-v3/contracts/protocol/pool/Pool.sol",
            "source_code": "// Pool",
            "name": "Pool",
            "compiler_version": "0.8.10",
            "additional_sources": [
                {
                    "file_path": "@aave/core-v3/contracts/interfaces/IPool.sol",
                    "source_code": "// IPool",
                }
            ],
        }
        bundle = build_source_bundle(payload)
        assert "contracts/protocol/pool/Pool.sol" in bundle.files
        assert "contracts/interfaces/IPool.sol" in bundle.files
        assert bundle.contract_name == "Pool"
        assert bundle.compiler_version == "0.8.10"

    def test_empty_bundle(self):
        bundle = build_source_bundle({})
        assert bundle.is_empty()
