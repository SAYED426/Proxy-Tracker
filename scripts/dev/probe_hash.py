import eth_utils
import eth_hash
from eth_hash.auto import keccak as k_auto

print("eth_utils keccak-ish:", [n for n in dir(eth_utils) if "keccak" in n.lower()])
print("eth_hash version:", getattr(eth_hash, "__version__", "?"))
print("auto keccak type:", type(k_auto))

try:
    from eth_utils import keccak as uk
    print("eth_utils.keccak ->", uk(b"abc").hex())
except Exception as e:
    print("eth_utils.keccak failed:", e)

try:
    print("auto instance:", k_auto(b"abc").hex())
except Exception as e:
    print("auto instance failed:", e)

try:
    print("auto class:", k_auto().update(b"abc").digest().hex())
except Exception as e:
    print("auto class failed:", e)

try:
    from Crypto.Hash import keccak as ck
    print("pycryptodome:", ck.new(digest_bits=256, data=b"abc").hexdigest())
except Exception as e:
    print("pycryptodome failed:", e)

try:
    import sha3  # noqa
    print("pysha3 available")
except Exception as e:
    print("pysha3 failed:", e)
