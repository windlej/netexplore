"""Tests for the git snapshot store and the snapshot engine loop.

Git operations go through the ``git`` CLI via subprocess (no third-party git
library). The end-to-end engine test fakes netmiko and asserts that shared
secrets never appear in any file under the snapshot repo.
"""

from __future__ import annotations

import json
from pathlib import Path

from netexplore.config.settings import Workspace
from netexplore.inventory.loader import load_inventory
from netexplore.snapshot import SnapshotEngine
from netexplore.snapshot.git_store import GitStore

INVENTORY_YAML = """\
credentials:
  - name: main
    username: admin
    password_env: NETEXPLORE_TEST_PW
devices:
  - name: core-rtr01
    host: 10.0.0.1
    platform: cisco_ios
    creds: main
  - name: bogus-dev
    host: 10.0.0.9
    platform: no_such_vendor
    creds: main
"""

CONFIG_WITH_SECRETS = """\
Building configuration...

hostname core-rtr01
!
enable secret 5 $1$abc$secretHash
!
username admin privilege 15 secret 5 $1$abc$secretHash
username operator password cisco123
!
snmp-server community s3cr3tRo R W
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.0
!
vlan 10
 name SERVERS
!
end
"""


def _make_workspace(tmp_path: Path) -> Workspace:
    home = tmp_path / "home"
    home.mkdir()
    workspace = Workspace(home=home)
    workspace.inventory_path.write_text(INVENTORY_YAML, encoding="utf-8")
    return workspace


def _repo_files(repo: Path) -> list[Path]:
    return [p for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts]


class _FakeConn:
    """Minimal netmiko connection returning a canned running config."""

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.disconnected = False

    def send_command(self, command: str) -> str:
        if command == "show running-config":
            return CONFIG_WITH_SECRETS
        return ""

    def disconnect(self) -> None:
        self.disconnected = True


# ---------------------------------------------------------------------------
# GitStore
# ---------------------------------------------------------------------------


def test_gitstore_init_creates_repo_and_gitignore(tmp_path: Path) -> None:
    store = GitStore(tmp_path / "repo")
    assert not store.initialized
    store.init_if_needed()
    assert store.initialized
    assert (tmp_path / "repo" / ".gitignore").exists()


def test_gitstore_write_and_commit(tmp_path: Path) -> None:
    store = GitStore(tmp_path / "repo")
    assert store.write("core-rtr01", "hostname core-rtr01\n") is True
    assert store.write("core-rtr01", "hostname core-rtr01\n") is False  # unchanged
    commit = store.commit("snapshot: 1 device(s): core-rtr01")
    assert commit is not None
    assert store.head() == commit
    assert (tmp_path / "repo" / "configs" / "core-rtr01.txt").exists()


def test_gitstore_commit_idempotent_when_nothing_changed(tmp_path: Path) -> None:
    store = GitStore(tmp_path / "repo")
    store.write("core-rtr01", "hostname core-rtr01\n")
    first = store.commit("first")
    assert first is not None
    assert store.commit("second no-op") is None  # no changes staged
    assert store.head() == first


def test_gitstore_safe_filename(tmp_path: Path) -> None:
    store = GitStore(tmp_path / "repo")
    store.write("../evil name.", "x")
    assert store.commit("init") is not None
    configs = tmp_path / "repo" / "configs"
    stored = [p for p in configs.iterdir() if p.is_file()]
    assert len(stored) == 1
    # No path separators and no leading-dot (``..``) segment: the file stays
    # inside configs/ and cannot escape the repo.
    assert stored[0].parent == configs
    assert "/" not in stored[0].name
    assert not stored[0].name.startswith("..")


# ---------------------------------------------------------------------------
# SnapshotEngine end-to-end
# ---------------------------------------------------------------------------


def test_engine_snapshots_sanitizes_and_commits(
    tmp_path: Path, monkeypatch
) -> None:
    from netexplore.snapshot import netmiko

    workspace = _make_workspace(tmp_path)
    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    monkeypatch.setattr(netmiko, "ConnectHandler", _FakeConn)

    records = SnapshotEngine(workspace).snapshot_devices(["core-rtr01"])

    assert len(records) == 1
    record = records[0]
    assert record.outcome == "ok"
    assert record.git_commit is not None

    # The secret never appears in any file under the snapshot repo.
    for path in _repo_files(workspace.repo_path):
        assert "cisco123" not in path.read_text(encoding="utf-8")
        assert "s3cr3tRo" not in path.read_text(encoding="utf-8")


def test_engine_stores_only_sanitized_config(tmp_path: Path, monkeypatch) -> None:
    from netexplore.snapshot import netmiko

    workspace = _make_workspace(tmp_path)
    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    monkeypatch.setattr(netmiko, "ConnectHandler", _FakeConn)

    engine = SnapshotEngine(workspace)
    records = engine.snapshot_all()

    by_name = {r.device: r for r in records}
    assert by_name["core-rtr01"].outcome == "ok"
    assert by_name["bogus-dev"].outcome == "failed"
    assert "no_such_vendor" in (by_name["bogus-dev"].error or "")

    stored = (workspace.repo_path / "configs" / "core-rtr01.txt").read_text(encoding="utf-8")
    assert "hostname core-rtr01" in stored
    assert "cisco123" not in stored
    assert "$1$abc$secretHash" not in stored


def test_engine_second_run_is_idempotent(tmp_path: Path, monkeypatch) -> None:
    from netexplore.snapshot import netmiko

    workspace = _make_workspace(tmp_path)
    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    monkeypatch.setattr(netmiko, "ConnectHandler", _FakeConn)

    engine = SnapshotEngine(workspace)
    first = engine.snapshot_devices(["core-rtr01"])[0]
    second = engine.snapshot_devices(["core-rtr01"])[0]
    assert first.git_commit == second.git_commit  # no diff churn on re-run

    # The DB index records both runs, each with a working commit pointer.
    import sqlite3

    conn = sqlite3.connect(str(workspace.db_path))
    try:
        rows = conn.execute(
            "SELECT outcome, git_commit FROM snapshots WHERE device = ? ORDER BY ts",
            ("core-rtr01",),
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 2
    assert all(outcome == "ok" and git_commit is not None for outcome, git_commit in rows)


def test_engine_records_failed_outcome_in_db(tmp_path: Path, monkeypatch) -> None:
    from netexplore.snapshot import netmiko

    workspace = _make_workspace(tmp_path)
    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    monkeypatch.setattr(netmiko, "ConnectHandler", _FakeConn)

    records = SnapshotEngine(workspace).snapshot_all()
    failed = next(r for r in records if r.device == "bogus-dev")
    assert failed.outcome == "failed"

    import sqlite3

    conn = sqlite3.connect(str(workspace.db_path))
    try:
        row = conn.execute(
            "SELECT outcome, error FROM snapshots WHERE device = ?", ("bogus-dev",)
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0] == "failed"
    assert row[1] == failed.error


def test_engine_persists_facts_sidecar_and_catalog(
    tmp_path: Path, monkeypatch
) -> None:
    """M4: the engine writes a structured sidecar and populates the catalog."""
    from netexplore.snapshot import netmiko

    workspace = _make_workspace(tmp_path)
    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    monkeypatch.setattr(netmiko, "ConnectHandler", _FakeConn)

    records = SnapshotEngine(workspace).snapshot_devices(["core-rtr01"])
    assert records[0].outcome == "ok"

    sidecar = workspace.repo_path / "configs" / "core-rtr01.facts.json"
    assert sidecar.exists()
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    assert "vlans" in payload
    assert "facts" in payload

    import sqlite3

    conn = sqlite3.connect(str(workspace.db_path))
    try:
        devices = conn.execute("SELECT name FROM devices").fetchall()
        assert ("core-rtr01",) in devices
    finally:
        conn.close()


def test_inventory_roundtrip_for_engine(
    tmp_path: Path, monkeypatch
) -> None:
    """Guard the fixture inventory still validates as legitimate M1 data."""
    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    inventory = load_inventory(_make_workspace(tmp_path).inventory_path)
    assert [d.name for d in inventory.devices] == ["core-rtr01", "bogus-dev"]
    assert inventory.credential("main").username == "admin"
