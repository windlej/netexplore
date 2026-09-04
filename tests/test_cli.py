"""Tests for the M4 CLI commands: diff, history, vlans.

Diff and history read the git snapshot store directly; vlans reads the SQLite
catalog. Fixtures build a two-commit git repo with a stored config plus a
catalog row for one device, and drive the commands through the Typer app.
"""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from netexplore.cli.main import app
from netexplore.config.settings import Workspace
from netexplore.platforms.types import Vlan
from netexplore.snapshot.git_store import GitStore
from netexplore.store import catalog

CONFIG_V1 = """\
hostname core-rtr01
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.0
!
vlan 10
 name SERVERS
!
end
"""

CONFIG_V2 = """\
hostname core-rtr01
!
interface GigabitEthernet0/0
 ip address 10.0.0.3 255.255.255.0
!
vlan 10
 name SERVERS
!
vlan 20
 name DMZ
!
end
"""

runner = CliRunner()


def _make_workspace(tmp_path: Path) -> Workspace:
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    store = GitStore(workspace.repo_path)
    store.write("core-rtr01", CONFIG_V1)
    store.commit("snapshot: core-rtr01 v1")
    store.write("core-rtr01", CONFIG_V2)
    store.commit("snapshot: core-rtr01 v2")

    conn = catalog.open_db(workspace.db_path)
    try:
        catalog.upsert_vlans(
            conn,
            "core-rtr01",
            [Vlan(vlan_id=10, name="SERVERS", status="active", interfaces=["Gi0/3"])],
            git_commit=store.head(),
            ts="2026-01-01T00:00:00Z",
        )
    finally:
        conn.close()
    return workspace


# ---------------------------------------------------------------------------
# diff
# ---------------------------------------------------------------------------


def test_diff_shows_changes_between_snapshots(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["diff", "core-rtr01", "--home", str(workspace.home)])
    assert result.exit_code == 0
    out = result.stdout
    # Base defaults to HEAD~1 (v1) and tip to HEAD (v2).
    assert "--- HEAD~1" in out
    assert "+++ HEAD" in out
    assert "- ip address 10.0.0.2" in out
    assert "+ ip address 10.0.0.3" in out
    assert "+vlan 20" in out


def test_diff_explicit_revisions(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    store = GitStore(workspace.repo_path)
    newest, oldest = store.log(max_count=2)
    result = runner.invoke(
        app,
        ["diff", "core-rtr01", oldest["commit"], newest["commit"], "--home", str(workspace.home)],
    )
    assert result.exit_code == 0
    assert "- ip address 10.0.0.2" in result.stdout
    assert "+ ip address 10.0.0.3" in result.stdout


def test_diff_identical_versions_reports_no_differences(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    store = GitStore(workspace.repo_path)
    head = store.head()
    assert head is not None
    result = runner.invoke(
        app, ["diff", "core-rtr01", head, head, "--home", str(workspace.home)]
    )
    assert result.exit_code == 0
    assert "no differences" in result.stdout


def test_diff_unknown_device_fails(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["diff", "ghost-device", "--home", str(workspace.home)])
    assert result.exit_code == 1
    assert "no snapshots found" in result.stderr


# ---------------------------------------------------------------------------
# history
# ---------------------------------------------------------------------------


def test_history_lists_commits(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["history", "--home", str(workspace.home)])
    assert result.exit_code == 0
    out = result.stdout
    assert "Snapshot History" in out
    assert "snapshot: core-rtr01 v1" in out
    assert "snapshot: core-rtr01 v2" in out


def test_history_filters_by_device(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["history", "core-rtr01", "--home", str(workspace.home)])
    assert result.exit_code == 0
    # No commits touch core-rtr01 in a second run so the filter stays stable.
    store = GitStore(workspace.repo_path)
    store.write("other-dev", "hostname other-dev\n")
    store.commit("snapshot: other-dev")
    result2 = runner.invoke(app, ["history", "core-rtr01", "--home", str(workspace.home)])
    assert result2.exit_code == 0
    assert "other-dev" not in result2.stdout
    assert "snapshot: core-rtr01 v2" in result2.stdout


def test_history_empty_store(tmp_path: Path) -> None:
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    GitStore(workspace.repo_path).init_if_needed()
    result = runner.invoke(app, ["history", "--home", str(workspace.home)])
    assert result.exit_code == 0
    assert "no snapshot history" in result.stdout


# ---------------------------------------------------------------------------
# vlans
# ---------------------------------------------------------------------------


def test_vlans_shows_catalog_table(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["vlans", "core-rtr01", "--home", str(workspace.home)])
    assert result.exit_code == 0
    out = result.stdout
    assert "VLANs" in out
    assert "SERVERS" in out
    assert "Gi0/3" in out


def test_vlans_unknown_device_fails(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["vlans", "ghost-device", "--home", str(workspace.home)])
    assert result.exit_code == 1
    assert "no VLANs catalogued" in result.stderr
