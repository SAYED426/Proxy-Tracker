"""Tests for the history engine's parsing of explorer payloads."""

from __future__ import annotations

from proxy_tracker import slots as S
from proxy_tracker.history import (
    _extract_decoded_address,
    _impl_from_topics,
    _looks_like_upgrade,
    _parse_timestamp,
    _upgrade_event_from_explorer_log,
)


class TestUpgradeEventParsing:
    def test_blockscout_v2_dict_decoded(self):
        entry = {
            "block_number": 25199939,
            "transaction_hash": "0xabc",
            "topics": [
                "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b",
                "0x000000000000000000000000728a138a4823392c2efa55e028d434f526fe03cf",
            ],
            "decoded": {
                "method_call": "Upgraded(address indexed implementation)",
                "method_id": "bc7cd75a",
                "parameters": [
                    {
                        "indexed": True,
                        "name": "implementation",
                        "type": "address",
                        "value": "0x728a138A4823392C2EFA55e028d434F526fE03CF",
                    }
                ],
            },
        }
        event = _upgrade_event_from_explorer_log(entry, "Upgraded(address)", "0xproxy")
        assert event is not None
        assert event.new_implementation == "0x728a138a4823392c2efa55e028d434f526fe03cf"
        assert event.block_number == 25199939
        assert event.tx_hash == "0xabc"

    def test_falls_back_to_topics(self):
        entry = {
            "block_number": 100,
            "topics": [
                "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b",
                "0x0000000000000000000000001111111111111111111111111111111111111111",
            ],
        }
        event = _upgrade_event_from_explorer_log(entry, "Upgraded(address)", "0xproxy")
        assert event is not None
        assert event.new_implementation == "0x" + "11" * 20

    def test_etherscan_hex_block_number(self):
        entry = {
            "blockNumber": "0x1800000",
            "transactionHash": "0xdef",
            "topics": [
                "0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b",
                "0x0000000000000000000000002222222222222222222222222222222222222222",
            ],
        }
        event = _upgrade_event_from_explorer_log(entry, "Upgraded(address)", "0xproxy")
        assert event is not None
        assert event.block_number == 0x1800000

    def test_ignores_unrelated_logs(self):
        entry = {"block_number": 1, "topics": ["0x" + "aa" * 32]}
        assert _upgrade_event_from_explorer_log(entry, "Upgraded(address)", "0xproxy") is None


class TestDecodedExtraction:
    def test_list_style_args(self):
        entry = {
            "decoded": [
                {"args": {"implementation": "0x" + "ab" * 20}},
            ]
        }
        assert _extract_decoded_address(entry) == "0x" + "ab" * 20

    def test_rejects_short_values(self):
        entry = {"decoded": {"parameters": [{"name": "implementation", "value": "0x1234"}]}}
        assert _extract_decoded_address(entry) is None

    def test_rejects_unknown_names(self):
        entry = {"decoded": {"parameters": [{"name": "somethingElse", "value": "0x" + "ab" * 20}]}}
        assert _extract_decoded_address(entry) is None


class TestTopicDecoding:
    def test_new_implementation_first(self):
        topics = [S.TOPIC_UPGRADED, "0x" + "0" * 24 + "33" * 20]
        assert _impl_from_topics(topics, "Upgraded(address)") == "0x" + "33" * 20

    def test_old_implementation_first(self):
        topics = [
            S.TOPIC_IMPLEMENTATION_CHANGED,
            "0x" + "0" * 24 + "11" * 20,
            "0x" + "0" * 24 + "22" * 20,
        ]
        assert _impl_from_topics(topics, "ImplementationChanged(address,address)") == "0x" + "22" * 20

    def test_missing_topics(self):
        assert _impl_from_topics([], "Upgraded(address)") is None


class TestMethodHeuristics:
    def test_upgrade_methods(self):
        assert _looks_like_upgrade("upgradeToAndCall")
        assert _looks_like_upgrade("upgradeTo")
        assert _looks_like_upgrade("setImplementation")
        assert _looks_like_upgrade("upgradeImplementation")

    def test_non_upgrade_methods(self):
        assert not _looks_like_upgrade("supply")
        assert not _looks_like_upgrade("borrow")
        assert not _looks_like_upgrade(None)


class TestTimestamps:
    def test_iso_string(self):
        assert _parse_timestamp("2026-05-29T08:50:47.000000Z") == 1780044647

    def test_epoch_seconds(self):
        assert _parse_timestamp(1779991847) == 1779991847

    def test_epoch_millis(self):
        assert _parse_timestamp(1779991847000) == 1779991847

    def test_garbage(self):
        assert _parse_timestamp("not a time") is None
        assert _parse_timestamp(None) is None
