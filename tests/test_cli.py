"""Tests for the M4/M5 CLI commands: diff, history, vlans.

Diff and history read the git snapshot store directly; vlans reads the SQLite
catalog. Fixtures build a two-commit git repo with a stored config plus a
catalog row for one device, and drive the commands through the Typer app.
M5 adds --stat/--word-diff/--all diff modes, history --format, and
GitStore.node_info.
"""

from __future__ import annotations

import csv
import io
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

LEAF_CONFIG = """\
hostname leaf-sw01
!
interface GigabitEthernet0/1
 shutdown
!
end
"""

EDGE_CONFIG = """\
hostname edge-sw01
!
interface GigabitEthernet0/2
 no shutdown
!
end
"""

SPINE_CONFIG = """\
hostname spine-rtr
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


def _make_workspace_all(tmp_path: Path) -> Workspace:
    """Four devices across two commits: one changed, one unchanged, one added,
    one removed (its config file is deleted before the second commit)."""
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    store = GitStore(workspace.repo_path)
    store.write("core-rtr01", CONFIG_V1)
    store.write("leaf-sw01", LEAF_CONFIG)
    store.write("spine-rtr", SPINE_CONFIG)
    store.commit("snapshot: first batch")
    store.write("core-rtr01", CONFIG_V2)
    store.write("edge-sw01", EDGE_CONFIG)
    (workspace.repo_path / "configs" / "spine-rtr.txt").unlink()
    store.commit("snapshot: second batch")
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


def test_diff_header_shows_subjects(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["diff", "core-rtr01", "--home", str(workspace.home)])
    assert result.exit_code == 0
    assert "--- HEAD~1 (snapshot: core-rtr01 v1)" in result.stdout
    assert "+++ HEAD (snapshot: core-rtr01 v2)" in result.stdout


def test_diff_stat_counts_lines(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["diff", "core-rtr01", "--stat", "--home", str(workspace.home)])
    assert result.exit_code == 0
    assert "4 insertions(+), 1 deletions(-)" in result.stdout


def test_diff_stat_identical_reports_no_differences(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    store = GitStore(workspace.repo_path)
    head = store.head()
    assert head is not None
    result = runner.invoke(
        app, ["diff", "core-rtr01", head, head, "--stat", "--home", str(workspace.home)]
    )
    assert result.exit_code == 0
    assert "no differences" in result.stdout


def test_diff_word_diff_highlights_changed_lines(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["diff", "core-rtr01", "--word-diff", "--home", str(workspace.home)])
    assert result.exit_code == 0
    out = result.stdout
    assert "- ip address 10.0.0.2 255.255.255.0" in out
    assert "+ ip address 10.0.0.3 255.255.255.0" in out
    assert "+vlan 20" in out  # pure insertion block still visible


def test_diff_all_lists_changed_unchanged_added_removed(tmp_path: Path) -> None:
    workspace = _make_workspace_all(tmp_path)
    result = runner.invoke(app, ["diff", "--all", "--home", str(workspace.home)])
    assert result.exit_code == 0
    out = result.stdout
    assert "== core-rtr01 [changed] ==" in out
    assert "- ip address 10.0.0.2 255.255.255.0" in out
    assert "+ ip address 10.0.0.3 255.255.255.0" in out
    assert "== leaf-sw01 [unchanged] ==" in out
    assert "== edge-sw01 [added] ==" in out
    assert "+hostname edge-sw01" in out
    assert "== spine-rtr [removed] ==" in out
    assert "-hostname spine-rtr" in out


def test_diff_all_stat_table(tmp_path: Path) -> None:
    workspace = _make_workspace_all(tmp_path)
    result = runner.invoke(app, ["diff", "--all", "--stat", "--home", str(workspace.home)])
    assert result.exit_code == 0
    out = result.stdout
    assert "Diff stat" in out
    assert "core-rtr01" in out
    assert "changed" in out
    assert "edge-sw01" in out
    assert "added" in out
    assert "removed" in out
    assert "unchanged" in out


def test_diff_all_empty_store(tmp_path: Path) -> None:
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    GitStore(workspace.repo_path).init_if_needed()
    result = runner.invoke(app, ["diff", "--all", "--home", str(workspace.home)])
    assert result.exit_code == 0
    assert "no configs found" in result.stdout


def test_diff_all_explicit_revisions(tmp_path: Path) -> None:
    workspace = _make_workspace_all(tmp_path)
    store = GitStore(workspace.repo_path)
    newest, oldest = store.log(max_count=2)
    result = runner.invoke(
        app,
        [
            "diff",
            "--all",
            oldest["commit"],
            newest["commit"],
            "--home",
            str(workspace.home),
        ],
    )
    assert result.exit_code == 0
    out = result.stdout
    assert "== edge-sw01 [added] ==" in out
    assert "== spine-rtr [removed] ==" in out
    assert f"--- {oldest['commit']}" in out


def test_node_info_resolves_revisions(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    store = GitStore(workspace.repo_path)
    info = store.node_info("HEAD~1")
    assert info is not None
    assert len(info["commit"]) == 40
    assert info["subject"] == "snapshot: core-rtr01 v1"
    assert info["author"]
    assert info["date"]
    head_info = store.node_info("HEAD")
    assert head_info is not None
    assert head_info["subject"] == "snapshot: core-rtr01 v2"


def test_node_info_missing_revision_returns_none(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    store = GitStore(workspace.repo_path)
    assert store.node_info("no-such-revision") is None
    bare = Workspace(home=tmp_path / "home-bare")
    bare.ensure_dirs()
    assert GitStore(bare.repo_path).node_info("HEAD") is None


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


def test_history_format_oneline(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["history", "--format", "oneline", "--home", str(workspace.home)]
    )
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    for line in lines:
        fields = line.split(" ", 3)
        assert len(fields) == 4
        assert len(fields[0]) == 8
        assert "@" in fields[2]  # author email
    assert any(line.endswith("snapshot: core-rtr01 v1") for line in lines)
    assert any(line.endswith("snapshot: core-rtr01 v2") for line in lines)


def test_history_format_csv(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["history", "--format", "csv", "--home", str(workspace.home)]
    )
    assert result.exit_code == 0
    rows = list(csv.reader(io.StringIO(result.stdout)))
    assert rows[0] == ["commit", "date", "author", "author_email", "message"]
    assert len(rows) == 3
    subjects = {row[4] for row in rows[1:]}
    assert "snapshot: core-rtr01 v1" in subjects
    assert "snapshot: core-rtr01 v2" in subjects
    assert all(len(row[0]) == 40 for row in rows[1:])


def test_history_format_invalid(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["history", "--format", "json", "--home", str(workspace.home)]
    )
    assert result.exit_code == 2
    assert "invalid --format" in result.stderr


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
