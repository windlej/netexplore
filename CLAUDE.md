# netexplore

Network documentation and snapshot tool: collects device configs over SSH (netmiko), scrubs
secrets, commits them to a git repo, and shows VLANs, topology and history in a CLI and a
Textual TUI. `PLAN.md` holds the architecture and the decisions already made.

**This repo is public.** Everything committed here can be read by anyone.

## Commands

```bash
uv sync --locked --extra dev      # plain `uv sync` leaves out pytest, ruff and mypy
uv run pytest                     # all tests; no devices, network or credentials needed
uv run pytest tests/test_cli.py   # one file
uv run ruff check .
uv run mypy netexplore            # strict
uv run netexplore --help
```

Tests, `ruff check` and `mypy` must pass before a change is done. CI runs the same three.
Do not run `ruff format` on files you are not otherwise changing: much of the code predates it,
and the noise would hide the real change.

## Layout

- `netexplore/inventory/`: inventory models, YAML loader, credentials from env vars or keyring
- `netexplore/platforms/`: one driver per vendor in `impl/`; shared parsing in `parsers.py`
- `netexplore/snapshot/`: collection engine, `sanitizer.py`, git store, run records
- `netexplore/store/`: SQLite catalog
- `netexplore/discovery/`, `netexplore/render/`: topology graph, ASCII and excalidraw output
- `netexplore/cli/`, `netexplore/tui/`: the two front ends

To add a vendor: a module in `platforms/impl/` with `@register_platform`, an import in
`platforms/impl/__init__.py`, and parser tests in `tests/test_platforms.py`.

## Rules

- Never commit real device configs, inventories, hostnames, public IPs or credentials. Tests and
  examples use made-up ones.
- Device output goes through the sanitizer before it is written to the snapshot repo. A change to
  `sanitizer.py` needs a test in `tests/test_sanitizer.py` for what it must hide.
- Credentials come from env vars or the keyring, never from a file in the workspace.
- Driver `parse_*` methods stay pure: text in, data out. Tests fake netmiko's `ConnectHandler`.
- Never connect to a real device from a test or an agent session. Live snapshots are run by the
  owner, on their own network.
- Ask before adding a dependency. Commit `uv.lock` with any dependency change.
- Work on a branch and open a pull request; do not push to `main`.
