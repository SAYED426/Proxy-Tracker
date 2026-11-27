"""Chain registry: chain id -> metadata + candidate RPC endpoints + explorer."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Chain:
    id: int
    name: str
    slug: str
    currency: str
    explorer: str
    rpcs: tuple[str, ...] = field(default_factory=tuple)
    # True when the chain's RPCs are expected to serve historical state
    # (eth_getStorageAt at old blocks). Used to warn in the UI.
    archive: bool = False


CHAINS: dict[int, Chain] = {
    1: Chain(
        1, "Ethereum", "ethereum", "ETH", "https://etherscan.io",
        (
            # Ordered by capability: tenderly serves historical state *and*
            # accepts very large eth_getLogs ranges, which is what a full
            # history scan needs. The others are fallbacks.
            "https://gateway.tenderly.co/public/mainnet",
            "https://eth.drpc.org",
            "https://eth-mainnet.public.blastapi.io",
            "https://rpc.mevblocker.io",
            "https://ethereum-rpc.publicnode.com",
            "https://eth.merkle.io",
        ),
    ),
    11155111: Chain(
        11155111, "Sepolia", "sepolia", "ETH", "https://sepolia.etherscan.io",
        ("https://ethereum-sepolia-rpc.publicnode.com", "https://rpc.sepolia.org"),
    ),
    42161: Chain(
        42161, "Arbitrum One", "arbitrum", "ETH", "https://arbiscan.io",
        (
            "https://arbitrum.drpc.org",
            "https://arbitrum-one-rpc.publicnode.com",
            "https://arb1.arbitrum.io/rpc",
            "https://1rpc.io/arb",
        ),
    ),
    421614: Chain(
        421614, "Arbitrum Sepolia", "arbitrum-sepolia", "ETH", "https://sepolia.arbiscan.io",
        ("https://arbitrum-sepolia-rpc.publicnode.com",),
    ),
    10: Chain(
        10, "OP Mainnet", "optimism", "ETH", "https://optimistic.etherscan.io",
        (
            "https://optimism.drpc.org",
            "https://optimism-rpc.publicnode.com",
            "https://mainnet.optimism.io",
            "https://1rpc.io/op",
        ),
    ),
    11155420: Chain(
        11155420, "OP Sepolia", "optimism-sepolia", "ETH", "https://sepolia-optimism.etherscan.io",
        ("https://optimism-sepolia-rpc.publicnode.com",),
    ),
    8453: Chain(
        8453, "Base", "base", "ETH", "https://basescan.org",
        (
            "https://base.drpc.org",
            "https://base-rpc.publicnode.com",
            "https://mainnet.base.org",
            "https://1rpc.io/base",
        ),
    ),
    84532: Chain(
        84532, "Base Sepolia", "base-sepolia", "ETH", "https://sepolia.basescan.org",
        ("https://base-sepolia-rpc.publicnode.com",),
    ),
    137: Chain(
        137, "Polygon", "polygon", "POL", "https://polygonscan.com",
        (
            "https://polygon.drpc.org",
            "https://polygon-bor-rpc.publicnode.com",
            "https://polygon-rpc.com",
            "https://1rpc.io/matic",
        ),
    ),
    56: Chain(
        56, "BNB Chain", "bsc", "BNB", "https://bscscan.com",
        (
            "https://bsc.drpc.org",
            "https://bsc-rpc.publicnode.com",
            "https://bsc-dataseed.binance.org",
            "https://1rpc.io/bnb",
        ),
    ),
    43114: Chain(
        43114, "Avalanche", "avalanche", "AVAX", "https://snowtrace.io",
        (
            "https://avalanche-c-chain-rpc.publicnode.com",
            "https://api.avax.network/ext/bc/C/rpc",
            "https://1rpc.io/avax",
        ),
    ),
    100: Chain(
        100, "Gnosis", "gnosis", "xDAI", "https://gnosisscan.io",
        (
            "https://gnosis.drpc.org",
            "https://gnosis-rpc.publicnode.com",
            "https://rpc.gnosischain.com",
            "https://1rpc.io/gnosis",
        ),
    ),
    250: Chain(
        250, "Fantom", "fantom", "FTM", "https://ftmscan.com",
        ("https://fantom-rpc.publicnode.com", "https://rpc.ftm.tools"),
    ),
    42220: Chain(
        42220, "Celo", "celo", "CELO", "https://celoscan.io",
        ("https://celo-rpc.publicnode.com", "https://forno.celo.org"),
    ),
    534352: Chain(
        534352, "Scroll", "scroll", "ETH", "https://scrollscan.com",
        ("https://scroll-rpc.publicnode.com", "https://1rpc.io/scroll"),
    ),
    59144: Chain(
        59144, "Linea", "linea", "ETH", "https://lineascan.build",
        ("https://linea-rpc.publicnode.com", "https://1rpc.io/linea"),
    ),
    324: Chain(
        324, "zkSync Era", "zksync", "ETH", "https://explorer.zksync.io",
        ("https://mainnet.era.zksync.io",),
    ),
    143: Chain(
        143, "Monad", "monad", "MON", "https://monadscan.com",
        ("https://rpc.monad.xyz", "https://monad-mainnet.drpc.org"),
    ),
    80094: Chain(
        80094, "Berachain", "berachain", "BERA", "https://berascan.com",
        ("https://rpc.berachain.com", "https://berachain-mainnet.gateway.tenderly.co"),
    ),
    999: Chain(
        999, "Hyperliquid", "hyperliquid", "HYPE", "https://hyperevmscan.io",
        ("https://rpc.hyperliquid.xyz/evm",),
    ),
    5000: Chain(
        5000, "Mantle", "mantle", "MNT", "https://explorer.mantle.xyz",
        ("https://rpc.mantle.xyz", "https://mantle-rpc.publicnode.com"),
    ),
    81457: Chain(
        81457, "Blast", "blast", "ETH", "https://blastscan.io",
        ("https://rpc.blast.io",),
    ),
    146: Chain(
        146, "Sonic", "sonic", "S", "https://sonicscan.org",
        ("https://rpc.soniclabs.com",),
    ),
    480: Chain(
        480, "World Chain", "worldchain", "ETH", "https://worldscan.org",
        ("https://worldchain-mainnet.gateway.tenderly.co",),
    ),
    57073: Chain(
        57073, "Ink", "ink", "ETH", "https://explorer.inkonchain.com",
        ("https://rpc-gravity.inkonchain.com",),
    ),
    130: Chain(
        130, "Unichain", "unichain", "ETH", "https://uniscan.xyz",
        ("https://mainnet.unichain.org",),
    ),
    2741: Chain(
        2741, "Abstract", "abstract", "ETH", "https://abscan.org",
        ("https://api.mainnet.abs.xyz",),
    ),
    252: Chain(
        252, "Fraxtal", "fraxtal", "frxETH", "https://fraxscan.com",
        ("https://rpc.frax.com",),
    ),
    98866: Chain(
        98866, "Plume", "plume", "PLUME", "https://explorer.plume.org",
        ("https://rpc.plume.org",),
    ),
    204: Chain(
        204, "opBNB", "opbnb", "BNB", "https://opbnbscan.com",
        ("https://opbnb-mainnet-rpc.bnbchain.org",),
    ),
    1868: Chain(
        1868, "Soneium", "soneium", "ETH", "https://soneium.blockscan.com",
        ("https://rpc.soneium.org",),
    ),
    7000: Chain(
        7000, "Zetachain", "zetachain", "ZETA", "https://zetachain.blockscan.com",
        ("https://zetachain-mainnet-archive.allthatnode.com:26683",),
    ),
    33139: Chain(
        33139, "ApeChain", "apechain", "APE", "https://apescan.io",
        ("https://rpc.apechain.org",),
    ),
}


def get_chain(chain_id: int) -> Chain | None:
    return CHAINS.get(chain_id)


def chain_by_slug(slug: str) -> Chain | None:
    slug = slug.strip().lower()
    for c in CHAINS.values():
        if c.slug == slug:
            return c
    return None


def resolve_chain(value: str | int) -> Chain:
    """Accept a chain id, a chain slug, or a chain name."""
    if isinstance(value, int):
        chain = CHAINS.get(value)
    else:
        raw = value.strip()
        if raw.isdigit():
            chain = CHAINS.get(int(raw))
        else:
            chain = chain_by_slug(raw) or next(
                (c for c in CHAINS.values() if c.name.lower() == raw.lower()), None
            )
    if chain is None:
        raise KeyError(f"unknown chain: {value!r}")
    return chain


def chain_label(chain_id: int) -> str:
    c = CHAINS.get(chain_id)
    return f"{c.name} ({chain_id})" if c else f"chain {chain_id}"
