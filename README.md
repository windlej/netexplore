# netexplore

Network documentation and snapshot tool.

- Multi-vendor config **snapshots** backed by a **git repo** (like Oxidized): collect → sanitize → commit only on change.
- **VLAN documentation** catalog (SQLite) that merges auto-observed VLANs from snapshots with human-added notes.
- **Topology** discovery via CDP/LLDP, rendered as Unicode/ASCII diagrams in the TUI, exportable to `.excalidraw`.
- **Textual TUI** (Dashboard / Devices / VLANs / Topology / Snapshots / Configs)
- **Extensible platform plugin layer** — every vendor is one module + a register decorator (3rd-party pluggable via `netexplore.platforms` entry point).

## Install

```bash
uv sync
uv run netexplore --help
```

## Quick start

```bash
# Create a workspace with an inventory
mkdir -p ~/.netexplore
cp examples/inventory.example.yaml ~/.netexplore/inventory.yaml
export NETEXPLORE_HOME=~/.netexplore
export NETADMIN_PW=secret

# Take a snapshot (also safe from cron)
uv run netexplore snapshot --all

# Open the TUI
uv run netexplore tui
```

See `PLAN.md` for the full roadmap and per-phase handoffs.