"""Tests for the M10 ``snapshot-group list`` view, the M11 per-device status
report, and their shared TUI "Group Runs" screen.

Like ``test_snapshot_group.py`` this sticks to stdlib tooling: no live device is
ever connected to (netmiko is monkeypatched with a fake connection), the CLI is
driven through the Typer ``CliRunner``, and the TUI is exercised headlessly
with ``asyncio.run`` + textual's Pilot.

The fixture builds two group branches in the snapshot store:

  * ``netexplore/group-dc1`` - two devices (``core-rtr01`` in ``configs/``,
    ``leaf-sw01`` in ``head_facts/``) of which only ``core-rtr01`` is live;
  * ``netexplore/group-dc2`` - one live device (``edge-fw01``, fortinet).

``snapshot-group --all`` then produces one ``runs/`` metadata record per group,
and the ``list`` / ``status`` commands plus the "Group Runs" TUI screen all
render that same JSON layer through ``netexplore.snapshot.groups.list_runs``
and ``report_devices``. ``leaf-sw01`` (present on the group branch but missing
from the live inventory and never snapshotted) is the ``pending`` case.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from typer.testing import CliRunner

from netexplore.cli.main import app
from netexplore.config.settings import Workspace
from netexplore.snapshot.git_store import GitStore
from netexplore.snapshot.groups import list_runs, read_run
from netexplore.tui import NetExploreApp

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
    site: dc1
  - name: edge-fw01
    host: 10.0.0.2
    platform: fortinet
    creds: main
    site: dc2
"""

CONFIG_WITH_SECRETS = """\
Building configuration...
!
hostname core-rtr01
!
enable secret 5 $1$abc$secretHash
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.0
!
end
"""

runner = CliRunner()


class _FakeConn:
    """Minimal netmiko connection serving configs for both platforms."""

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs

    def send_command(self, command: str) -> str:
        if command in ("show running-config", "show full-configuration"):
            return CONFIG_WITH_SECRETS
        return ""

    def disconnect(self) -> None:
        pass


def _facts_json(hostname: str, vendor: str = "Cisco") -> str:
    """A minimal stored-facts sidecar payload."""
    return json.dumps(
        {
            "facts": {"hostname": hostname, "vendor": vendor},
            "vlans": [],
            "neighbors": [],
            "interfaces": [],
        }
    )


def _git(repo: Path, *args: str) -> str:
    """Run a git command inside the snapshot store repo and return stdout."""
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _make_workspace(tmp_path: Path) -> Workspace:
    """A workspace with two group branches: dc1 (2 devices, 1 live) and dc2 (1)."""
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    workspace.inventory_path.write_text(INVENTORY_YAML, encoding="utf-8")

    repo = workspace.repo_path
    store = GitStore(repo)
    store.init_if_needed()
    store.commit("init")
    base = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")

    _git(repo, "checkout", "-b", "netexplore/group-dc1")
    store.write_facts("core-rtr01", _facts_json("core-rtr01"))
    head_facts = repo / "head_facts"
    head_facts.mkdir(parents=True, exist_ok=True)
    (head_facts / "leaf-sw01.facts.json").write_text(_facts_json("leaf-sw01"), encoding="utf-8")
    store.commit("group: dc1 facts")
    _git(repo, "checkout", base)

    _git(repo, "checkout", "-b", "netexplore/group-dc2")
    store.write_facts("edge-fw01", _facts_json("edge-fw01", vendor="Fortinet"))
    store.commit("group: dc2 facts")
    _git(repo, "checkout", base)
    return workspace


def _snapshot_all(workspace: Workspace, monkeypatch) -> None:
    """Run ``snapshot-group --all`` against the fake connection."""
    from netexplore.snapshot import netmiko

    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    monkeypatch.setattr(netmiko, "ConnectHandler", _FakeConn)
    result = runner.invoke(app, ["snapshot-group", "--all", "--home", str(workspace.home)])
    assert result.exit_code == 0, result.stderr


def _date() -> str:
    return datetime.now(UTC).strftime("%Y%m%d")


def test_snapshot_group_list_renders_runs_table(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)

    result = runner.invoke(
        app,
        ["snapshot-group", "list", "--home", str(workspace.home)],
        env={"COLUMNS": "240"},
    )
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    date = _date()
    assert "Group Runs" in out
    assert f"dc1-{date}-00" in out
    assert f"dc2-{date}-00" in out
    assert "core-rtr01 ok" in out
    assert "edge-fw01 ok" in out
    assert "netexplore/group-dc1" in out
    assert "netexplore/group-dc2" in out
    assert "dc1: 1 run(s), 1/2 device(s) live, 1 snapshot(s) catalogued" in out
    assert "dc2: 1 run(s), 1/1 device(s) live, 1 snapshot(s) catalogued" in out
    assert "TOTAL: 2 group(s), 2 run(s), 2/3 device(s) live, 2 snapshot(s) catalogued" in out


def test_snapshot_group_list_csv_mirrors_table(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)

    result = runner.invoke(
        app, ["snapshot-group", "list", "--format", "csv", "--home", str(workspace.home)]
    )
    assert result.exit_code == 0, result.stderr
    rows = list(csv.reader(io.StringIO(result.stdout)))
    assert rows[0] == [
        "name",
        "group",
        "date",
        "ts",
        "branch",
        "live",
        "recorded",
        "ok",
        "failed",
        "devices",
    ]
    assert len(rows) == 3  # header + dc1 + dc2
    by_name = {row[0]: row for row in rows[1:]}
    date = _date()
    dc1 = by_name[f"dc1-{date}-00"]
    dc2 = by_name[f"dc2-{date}-00"]
    assert dc1[1] == "dc1"
    assert dc1[2] == date
    assert dc1[4] == "netexplore/group-dc1"
    assert dc1[5:9] == ["1", "1", "1", "0"]  # live, recorded, ok, failed
    assert "core-rtr01 ok @" in dc1[9]  # per-device outcome + commit
    assert dc2[5:9] == ["1", "1", "1", "0"]
    assert "edge-fw01 ok @" in dc2[9]
    assert "TOTAL" not in result.stdout  # csv stays machine-mirrored, no summary


def test_snapshot_group_list_filters_by_group(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)

    result = runner.invoke(
        app,
        ["snapshot-group", "list", "--group", "dc2", "--home", str(workspace.home)],
        env={"COLUMNS": "240"},
    )
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    date = _date()
    assert f"dc2-{date}-00" in out
    assert f"dc1-{date}-00" not in out
    assert "netexplore/group-dc1" not in out
    assert "TOTAL: 1 group(s), 1 run(s), 1/1 device(s) live, 1 snapshot(s) catalogued" in out


def test_snapshot_group_list_empty_runs_dir_fails(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["snapshot-group", "list", "--home", str(workspace.home)])
    assert result.exit_code == 1
    assert "no group runs found" in result.stderr


def test_snapshot_group_list_invalid_format_fails(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)
    result = runner.invoke(
        app, ["snapshot-group", "list", "--format", "json", "--home", str(workspace.home)]
    )
    assert result.exit_code == 2
    assert "invalid --format" in result.stderr


def test_read_run_and_list_runs_round_trip_metadata(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)

    runs = list_runs(workspace.runs_dir)
    assert len(runs) == 2
    by_group = {run.group: run for run in runs}
    dc1 = by_group["dc1"]
    assert dc1.name == f"dc1-{_date()}-00"
    assert dc1.devices == ["core-rtr01", "leaf-sw01"]
    assert dc1.live_devices == ["core-rtr01"]
    assert len(dc1.records) == 1
    assert dc1.records[0].outcome == "ok"
    assert dc1.records[0].git_commit
    assert dc1.uncommitted == [] or all(len(row) == 3 for row in dc1.uncommitted)

    filtered = list_runs(workspace.runs_dir, group="dc2")
    assert [run.group for run in filtered] == ["dc2"]

    bogus = workspace.runs_dir / "not-a-run.json"
    bogus.write_text("{not valid json", encoding="utf-8")
    assert read_run(bogus) is None
    assert read_run(workspace.runs_dir / "missing.json") is None
    assert len(list_runs(workspace.runs_dir)) == 2  # corrupt record is skipped


def test_group_runs_surface_in_tui(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)
    app_under_test = NetExploreApp(workspace=workspace)
    date = _date()

    async def run() -> None:
        async with app_under_test.run_test(size=(170, 44)) as pilot:
            await app_under_test.switch_screen("group-runs")
            await pilot.pause()
            shot = app_under_test.export_screenshot(simplify=True)
            assert "Group" in shot and "Runs" in shot  # page title (nbsp in svg)
            assert f"dc1-{date}-00" in shot
            assert f"dc2-{date}-00" in shot
            assert "core-rtr01" in shot  # per-device row from the runs/ record
            assert "edge-fw01" in shot
            assert "ok" in shot
            assert "TOTAL" in shot  # summary line rendered

    asyncio.run(run())


def test_snapshot_group_status_table(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)
    date = _date()

    result = runner.invoke(
        app,
        ["snapshot-group", "status", "--home", str(workspace.home)],
        env={"COLUMNS": "240"},
    )
    assert result.exit_code == 0, result.output
    assert "Device Status" in result.output
    assert "core-rtr01" in result.output and "edge-fw01" in result.output
    assert "leaf-sw01" in result.output  # group member absent from live inventory
    assert "pending" in result.output
    assert f"dc1-{date}-00" in result.output
    assert "PENDING: 1 device(s): leaf-sw01" in result.output
    assert "LAST SEEN: newest run across devices is " in result.output
    assert "TOTAL: 3 device(s), 2 live, 2 ok, 0 failed, 1 pending" in result.output


def test_snapshot_group_status_csv(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)
    date = _date()

    result = runner.invoke(
        app,
        ["snapshot-group", "status", "--format", "csv", "--home", str(workspace.home)],
    )
    assert result.exit_code == 0, result.output
    rows = list(csv.DictReader(result.output.splitlines()))
    assert [line for line in result.output.splitlines() if line][0] == (
        "device,groups,live,last_run,outcome,git_commit,error"
    )
    by_device = {row["device"]: row for row in rows}
    assert set(by_device) == {"core-rtr01", "edge-fw01", "leaf-sw01"}
    assert by_device["core-rtr01"]["groups"] == "dc1"
    assert by_device["core-rtr01"]["live"] == "yes"
    assert by_device["core-rtr01"]["last_run"] == f"dc1-{date}-00"
    assert by_device["core-rtr01"]["outcome"] == "ok"
    assert by_device["edge-fw01"]["last_run"] == f"dc2-{date}-00"
    assert by_device["edge-fw01"]["groups"] == "dc2"
    assert by_device["leaf-sw01"]["live"] == "no"
    assert by_device["leaf-sw01"]["last_run"] == ""
    assert by_device["leaf-sw01"]["outcome"] == "pending"
    assert by_device["leaf-sw01"]["error"] == "not seen in any run"


def test_snapshot_group_status_preflight_pending_without_runs(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)  # branches exist but nothing snapshotted yet

    result = runner.invoke(
        app,
        ["snapshot-group", "status", "--home", str(workspace.home)],
        env={"COLUMNS": "240"},
    )
    assert result.exit_code == 0, result.output
    assert "core-rtr01" in result.output and "leaf-sw01" in result.output
    assert "pending" in result.output
    assert "no device has a recorded run yet" in result.output
    assert "TOTAL: 3 device(s), 2 live, 0 ok, 0 failed, 3 pending" in result.output


def test_snapshot_group_status_filters_by_group(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)

    result = runner.invoke(
        app,
        ["snapshot-group", "status", "--group", "dc2", "--home", str(workspace.home)],
        env={"COLUMNS": "240"},
    )
    assert result.exit_code == 0, result.output
    assert "edge-fw01" in result.output
    assert "leaf-sw01" not in result.output and "core-rtr01" not in result.output
    assert "TOTAL: 1 device(s), 1 live, 1 ok, 0 failed, 0 pending" in result.output


def test_snapshot_group_status_unknown_group_fails(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["snapshot-group", "status", "--group", "nope", "--home", str(workspace.home)]
    )
    assert result.exit_code == 1
    assert "no group branch found for 'nope'" in result.output


def test_snapshot_group_status_no_branches_fails(tmp_path: Path, monkeypatch) -> None:
    bare = Workspace(home=tmp_path / "bare")  # fresh store, no group branches
    bare.ensure_dirs()
    result = runner.invoke(
        app, ["snapshot-group", "status", "--home", str(bare.home)]
    )
    assert result.exit_code == 1
    assert "no group branches found" in result.output


def test_snapshot_group_status_invalid_format_fails(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)
    result = runner.invoke(
        app,
        ["snapshot-group", "status", "--format", "json", "--home", str(workspace.home)],
    )
    assert result.exit_code == 2
    assert "invalid --format" in result.output


def test_device_status_surfaces_in_tui(tmp_path: Path, monkeypatch) -> None:
    workspace = _make_workspace(tmp_path)
    _snapshot_all(workspace, monkeypatch)
    app_under_test = NetExploreApp(workspace=workspace)
    date = _date()

    async def run() -> None:
        async with app_under_test.run_test(size=(170, 44)) as pilot:
            await app_under_test.switch_screen("group-runs")
            await pilot.pause()
            shot = app_under_test.export_screenshot(simplify=True)
            assert "Device" in shot  # status subsection heading
            assert "core-rtr01" in shot
            assert "edge-fw01" in shot
            assert "leaf-sw01" in shot  # pending device surfaced from the group branch
            assert "pending" in shot
            assert date in shot  # latest run ids come through the status table too

    asyncio.run(run())
