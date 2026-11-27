"""Single point of truth for keccak-256.

``eth-hash`` exposes different call shapes depending on version and backend
(``keccak(preimage)`` vs ``keccak(text=...)`` vs a class that must be
instantiated). Everything in this project goes through :func:`keccak` so a
backend swap can never change the hashing semantics underneath us.
"""

from __future__ import annotations


def _make_keccak():
    # Preferred: eth_utils' ready-to-use instance.
    try:
        from eth_utils import keccak as _eth_utils_keccak

        _eth_utils_keccak(b"")  # smoke test: raises if no backend installed
        return _eth_utils_keccak
    except Exception:  # noqa: BLE001
        pass

    # Fallback: eth_hash with an explicit backend.
    try:
        from eth_hash.auto import keccak as _cls

        instance = _cls()
        instance(b"")
        return instance
    except Exception:  # noqa: BLE001
        pass

    # Last resort: pycryptodome directly.
    try:
        from Crypto.Hash import keccak as _ck

        def _pycryptodome(data: bytes) -> bytes:
            return _ck.new(digest_bits=256, data=data).digest()

        _pycryptodome(b"")
        return _pycryptodome
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "No keccak-256 backend available. Install with: "
            'uv add "eth-hash[pycryptodome]" or pip install pycryptodome'
        ) from exc


_keccak = _make_keccak()


def keccak(data: bytes) -> bytes:
    """keccak-256 of ``data``."""
    return _keccak(bytes(data))


def keccak_hex(data: bytes) -> str:
    """0x-prefixed keccak-256 of ``data``."""
    return "0x" + keccak(data).hex()


def keccak_text(text: str | bytes) -> bytes:
    """keccak-256 of a UTF-8 string (or of raw bytes)."""
    if isinstance(text, str):
        text = text.encode("utf-8")
    return keccak(text)
