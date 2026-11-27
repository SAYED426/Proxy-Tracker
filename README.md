# proxy-tracker

**Every implementation an upgradeable proxy has ever had — and what changed between them.**

When a protocol upgrades its proxy, the old implementation usually just vanishes
from the explorer UI. Two weeks later nobody can answer *"what was the code at
block 19,000,000?"* — which is exactly the question you need when auditing a
loss, reviewing an incident, or diffing a vulnerability that was patched in v2.

`proxy-tracker` answers it for any EIP-1967 / Transparent / UUPS / Beacon /
Diamond / clone proxy:

- **Detect** the proxy pattern and where the implementation pointer lives
- **Enumerate** every implementation the proxy ever had, with block, timestamp
  and the transaction that caused the upgrade
- **Diff** any two implementations: bytecode, function selectors and full ABI

---

## Quick start

```bash
cd proxy-tracker
uv sync --extra dev

# CLI
uv run proxy-tracker scan 1 0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2
uv run proxy-tracker serve            # dashboard on http://127.0.0.1:8811
```

Without `uv`, the equivalent setup is:

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
proxy-tracker scan 1 0x87870Bca3F3fD6335c3F4ce8392D69350B4fA4E2
```

Then open <http://127.0.0.1:8811>, paste an address, and hit **Track**.

---

## What it shows

For Aave V3 Pool (`0x87870Bca…4fA4E2`) it recovers the complete timeline:

```
#  implementation                               block      date          event
1  0xfcc00a1e250644d89af0df661bc6f04891e21585  16291127   2022-12-29    (original)
2  0xf1cd4193bbc1ad4a23e833170f49d60f3d35a621  17214196   2023-05-08    Upgraded(address)
3  0x5faab9e1adbddad0a08734be8a52185fd6558e14  18979695   2024-01-11    Upgraded(address)
…
11 0x728a138a4823392c2efa55e028d434f526fe03cf  25199939   2026-05-29    Upgraded(address)  ← current
```

Each version links to the transaction that produced it, and to a **diff** against
the version it replaced.

### The diff

Comparing two implementations covers three layers:

| Layer | What it catches |
|---|---|
| **Bytecode** | size and keccak hash, plus a metadata-stripped hash so two builds of the same source are not reported as different |
| **Function selectors** | functions added, removed or changed — works even when the contract is not verified |
| **ABI** | full function, event and error comparison when the explorer has the source |
| **Storage layout** | variables added, removed, **moved** or retyped — the change that actually breaks production |

The storage-layout comparison compiles both implementations with Foundry and
compares the layouts slot by slot. Struct definitions are resolved recursively,
so a change *inside* a struct is caught rather than hidden behind a compiler
artifact.

Two traps this avoids, both of which produce confident nonsense:

- Foundry's type labels embed AST ids (`t_struct(Foo)12510_storage`), which
  shift between compilations of identical source. They are stripped, and struct
  members are expanded, before comparing.
- The compiler reports *remapped* import paths, so the missing package cannot
  be identified from the error message. Imports are read out of the source
  instead, and known packages (OpenZeppelin, forge-std, solady) are cloned into
  the throwaway project.

Storage-layout comparison needs `forge` on `PATH` and a compiler for the
contract's pinned solc version; when either is missing the diff says so rather
than implying the layouts match.

---

## How the history is found

There is no single source that has everything, so the tracker tries four
engines in order and always reports which one produced the answer.

| Engine | How | Exact? | Needs |
|---|---|---|---|
| `rpc-logs` | `eth_getLogs` in parallel chunks | yes | an RPC that accepts large block ranges |
| `explorer-logs` | the explorer's log index, filtered by topic | yes | Blockscout (keyless) or Etherscan |
| `explorer-txs` | enumerate upgrade transactions, read their receipts | yes | Blockscout (keyless) or Etherscan |
| `storage-sample` | sample the implementation slot, binary-search each change | approximate | an **archive** node |

Notes that matter in practice:

- **Free RPCs differ wildly.** Tenderly's public endpoint serves 500,000-block
  log ranges; publicnode caps at 10,000; some refuse `eth_getLogs` entirely.
  The scanner probes for the largest range a node accepts and then fetches all
  chunks concurrently.
- **The original implementation is not in any event** — the proxy was deployed
  with it. It is recovered by reading the implementation slot at the deployment
  block, falling back to decoding the proxy's constructor arguments.
- **Explorer APIs rate-limit hard.** Public Blockscout instances return 429
  under load. Every call is retried with backoff and has a short timeout, so a
  slow explorer degrades to the next engine instead of hanging the UI.

### Proxy pattern detection

| Pattern | How it is recognised |
|---|---|
| EIP-1967 Transparent / admin-gated | proxy exposes `admin()` / `changeAdmin()`, **or** `implementation()`/`admin()` revert for non-admin callers (the `ifAdmin` pattern) |
| EIP-1967 UUPS | proxy exposes `upgradeToAndCall` but no admin surface |
| EIP-1967 Beacon | the beacon slot is set; the implementation is resolved through the beacon |
| EIP-1822 | the `PROXIABLE` slot is set |
| OpenZeppelin v2/v3 | the `org.zeppelinos.proxy.implementation` slot is set |
| Clone (ERC-1167 / Solady) | the runtime code embeds the implementation address |
| Diamond (EIP-2535) | `diamondCut` / `facetAddresses` in the dispatcher |

Slot values are **computed from their spec strings at import time** rather than
pasted as hex, so a transcription error cannot slip through review. The tests
assert the resulting constants against the published values.

---

## CLI

```
proxy-tracker chains                       # supported chains
proxy-tracker scan <chain> <address>       # detect + history
proxy-tracker scan <chain> <addr> --json   # machine readable
proxy-tracker diff <chain> <before> <after>
proxy-tracker watch <chain> <address> --label "Aave V3"
proxy-tracker unwatch <chain> <address>
proxy-tracker list                         # watchlist + tracked proxies
proxy-tracker scan-watchlist               # re-scan everything you watch
proxy-tracker config
proxy-tracker serve                        # web dashboard
```

## HTTP API

| Endpoint | Purpose |
|---|---|
| `GET /` | dashboard |
| `GET /proxy/{chain}/{address}` | proxy detail page |
| `GET /diff/{chain}/{before}/{after}` | diff page |
| `GET /api/proxy/{chain}/{address}` | full report as JSON |
| `POST /api/proxy/{chain}/{address}/scan` | force a rescan |
| `GET /api/diff/{chain}/{before}/{after}` | diff as JSON |
| `GET /api/chains` | chain registry |
| `GET/POST/DELETE /api/watchlist` | watchlist |
| `GET /api/tracked` | everything scanned so far |
| `GET /health` | liveness |

Interactive docs at `/docs`, OpenAPI schema at `/openapi.json`.

---

## Configuration

Copy `.env.example` to `.env`. Everything is optional — the defaults work
against public endpoints.

### Use an API key for anything beyond a quick look

The public endpoints are fine for a scan or two, but they are rate limited and
a full history scan is a few dozen requests per chain. Hitting the limits is
easy and the failure is visible: the scan reports an incomplete history rather
than pretending to be complete.

For regular use, set:

```bash
PT_RPC_URLS={"1":"https://eth-mainnet.g.alchemy.com/v2/<KEY>","42161":"…"}
PT_EXPLORER_API_KEY=<ETHERSCAN_V2_KEY>
```

One Etherscan V2 key covers every Etherscan-family chain and unlocks the
`proxy` module's `eth_getLogs`, which is the fastest way to get a complete
history. Blockscout covers several chains keylessly, but its public API is
throttled and some instances answer 403 to non-browser clients — the tracker
notices and falls back rather than hanging.

| Variable | Default | Meaning |
|---|---|---|
| `PT_RPC_URLS` | `{}` | JSON map of chain id → RPC URL, e.g. `{"1":"https://…"}` |
| `PT_RPC_EXTRA` | `{}` | JSON map of chain id → list of fallback URLs |
| `PT_EXPLORER_API_KEY` | – | Etherscan V2 key (one key covers every Etherscan chain) |
| `PT_BLOCKSCOUT_API` | – | Blockscout base URL to prefer |
| `PT_LOG_CHUNK_SIZE` | `500000` | starting block range for `eth_getLogs` |
| `PT_MAX_LOG_REQUESTS` | `600` | hard cap on log requests per scan |
| `PT_DATABASE_URL` | `sqlite+aiosqlite:///./data/proxy_tracker.db` | storage |
| `PT_HOST` / `PT_PORT` | `127.0.0.1` / `8811` | dashboard bind address |

---

## Development

```bash
uv sync --extra dev
uv run pytest -q          # 62 tests, no network required
uv run ruff check .        # scripts/dev/ diagnostic probes are excluded
uv run uvicorn proxy_tracker.api:app --reload --reload-dir src
```

The test suite covers slot/selector constants, keccak vectors, clone bytecode
parsing, ABI diffing, the RPC client's batching/failover/chain-verification,
and the explorer payload parsers. No test touches the network.

### Layout

```
src/proxy_tracker/
  slots.py      storage slots, event topics, selectors, bytecode fingerprints
  hashing.py    one keccak implementation, one import site
  chains.py     chain registry + RPC endpoints
  rpc.py        async JSON-RPC client: batching, retry, failover, chain checks
  detection.py  proxy pattern detection
  history.py    the four history engines + original-implementation recovery
  explorer.py   Blockscout + Etherscan backends
  diffing.py    bytecode / selector / ABI diffing
  layout.py     storage-layout extraction and comparison (Foundry)
  storage.py    SQLAlchemy models
  service.py    orchestration
  api.py        FastAPI app
  cli.py        Typer CLI
  web/          templates, CSS, JS
scripts/        operational scripts (dev/ holds the diagnostic probes)
```

### Scripts

```bash
bash scripts/setup.sh        # uv sync + import check
bash scripts/test.sh         # pytest
bash scripts/serve.sh        # run the dashboard
bash scripts/smoke.sh 1 0x… # scan a proxy from the CLI
bash scripts/verify_ui.sh    # end-to-end check of the rendered pages
```

---

## Known limits

- **Diamond proxies** (EIP-2535) store facets in a mapping, not a single
  implementation slot. The tracker detects them and points you at the facet
  timeline instead of inventing a single-address history.
- **Clone proxies** cannot be upgraded in place; the implementation is baked
  into the bytecode. They are reported as not upgradeable.
- **The original implementation** is only recoverable if the node serves
  historical state at the deployment block, or the proxy's constructor
  arguments name it.
- **A proxy that never emitted an upgrade event** can only be reconstructed
  from historical storage, which needs an archive node.
- **Storage-layout comparison** needs the contract's source to compile with
  the pinned compiler and its imports to be resolvable. Contracts that depend
  on private or unpublished packages cannot be compared; the diff reports that
  the comparison was not possible instead of guessing.

---

## License

MIT
