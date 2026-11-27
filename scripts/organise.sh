#!/usr/bin/env bash
# Move the exploratory diagnostic scripts into scripts/dev/.
set -euo pipefail
cd /home/naroww/proxy-tracker/scripts
mkdir -p dev

for f in probe_*.py debug_*.py print_consts.py profile_scan.py; do
  [ -e "$f" ] || continue
  mv "$f" dev/
done

cat > dev/README.md <<'EOF'
# Diagnostic scripts

These are the probes written while working out how each data source actually
behaves. They are not part of the tool, but they document *why* the tool is
built the way it is - and they are the fastest way to re-check an assumption
when a provider changes its behaviour.

They all take a while and hit public endpoints, so run them individually:

| Script | What it answers |
|---|---|
| `probe_chain.py` | which candidate addresses are real proxies, and how `getLogs` behaves |
| `probe_ranges.py` | the `eth_getLogs` block-range limit of each free RPC |
| `probe_latency.py` | per-endpoint latency for the calls a scan actually makes |
| `probe_explorer.py` | which explorer APIs work without a key |
| `probe_blockscout.py` | the shape of Blockscout's v2 payload |
| `probe_source_struct.py` | where the verified source and remappings live |
| `probe_hash.py` | which keccak backend is installed |
| `probe_clone.py` | clone bytecode shapes |
| `probe_layout.py` | end-to-end storage-layout extraction |
| `probe_layout_timeline.py` | storage-layout diffs across a whole upgrade timeline |
| `debug_*.py` | one-off reproductions of a specific failure |

Run one with:

    bash ../py.sh dev/probe_ranges.py
EOF

echo "--- scripts/ ---"
ls -1
echo "--- scripts/dev/ ---"
ls -1 dev/
