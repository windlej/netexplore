# netexplore — Plan & Phase Handoffs

Decisions locked in:
- Storage: git repo (source of truth for configs/snapshots) + local SQLite (VLAN catalog, device metadata, snapshot index).
- TUI topology: Unicode/ASCII box-drawing renderer (zero external image deps). Bonus `.excalidraw` export.
- Toolchain: `uv`.
- Credentials: env vars + optional `keyring`; never plaintext on disk.
- MVP: core snapshot git loop + multi-vendor configs first; TUI/topology/VLAN docs layered on top.

## Architecture

```
 inventory.yaml ──► Inventory (pydantic) ──► Credentials (env/keyring)
                                               │
                 ┌─────────────────────────────┘
                 ▼
        Platform plugin registry (entry-point backed)
     ┌──────────┬──────────┬───────────┬───────────┬──────────┐
  cisco_ios  cisco_nxos  juniper    fortinet  extreme_exos aruba_aoscx
  (any vendor = new module + entry point; 3rd-party pluggable)
                 │
        Snapshot engine (parallel, per-device timeout)
                 │
   ┌─────────────┴─────────────┐
   ▼                           ▼
 git repo (configs/*,           SQLite (vlans, devices,
 facts, vlans, neighbors,       snapshots index, topology)
 interfaces, MANIFEST)               │
   │                                 │
   ▼                                 ▼
   Diff/history ◄── CLI ──► Textual TUI (Dashboard/Devices/VLANs/
                                 Topology/Snapshots/Configs)
                                 │
                          Topology: graph → layered layout
                          → ASCII renderer (in-TUI)
                          → .excalidraw JSON export
```

## Roadmap

- **M0** Scaffold: uv project, package skeleton, README, PLAN, gitignore. ✅
- **M1** Inventory + credentials (pydantic models, YAML loader, env/keyring resolution) + tests.
- **M2** Platform plugin framework + drivers for Cisco IOS, Cisco NX-OS, Juniper JunOS, Fortinet
  FortiOS, Extreme EXOS, Aruba OS-CX (config/facts/vlans/neighbors/interfaces).
- **M3** Snapshot engine + git store + sanitizer.
- **M4** CLI: `snapshot`, `history`, `diff`, `vlans`, `topology`, `export excalidraw`, `tui`.
- **M5** Diff views (CLI + TUI component).
- **M6** Topology: discovery crawl, graph model, layered layout, ASCII renderer, excalidraw export.
- **M7** SQLite catalog: VLAN docs, device metadata, snapshot index.
- **M8** Textual TUI: Dashboard / Devices / VLANs / Topology / Snapshots / Configs screens.
- **M9** Tests (fake-netmiko per vendor, git/sqlite temp harnesses, TUI pilot), README + cron examples, polish.

Each phase is committed to git; a handoff prompt is provided at the end of each phase for a fresh
conversation.