"""Tests for the M8 Textual TUI (netexplore/tui).

The tests drive the app through textual's headless ``Pilot`` against a fake,
on-disk workspace (git store + SQLite catalog populated with two devices,
vlans, snapshot runs, and a topology). No device connection or live terminal
is required; screenshots are rendered to SVG by ``export_screenshot`` and
asserted on.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from typer.testing import CliRunner

from netexplore.cli.main import app
from netexplore.config.settings import Workspace
from netexplore.inventory.models import Device
from netexplore.platforms.types import DeviceFacts, Neighbor, Vlan
from netexplore.snapshot.git_store import GitStore
from netexplore.store import catalog
from netexplore.tui import NetExploreApp

CORE_CONFIG = """\
hostname core-rtr01
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.0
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

FW_CONFIG = """\
hostname edge-fw01
config system interface
    edit "port1"
    next
end
"""

runner = CliRunner()


def _neighbor(local: str, remote: str, remote_int: str | None = None) -> Neighbor:
    return Neighbor(local_int=local, remote_device=remote, remote_int=remote_int)


def _facts_json(vendor: str, neighbors: list[Neighbor]) -> str:
    return json.dumps(
        {"facts": {"hostname": "dev", "vendor": vendor}, "neighbors": [n.__dict__ for n in neighbors]}
    )


def _make_workspace(tmp_path: Path) -> Workspace:
    """A populated workspace: 2-commit git store, devices, vlans, snapshot runs.

    ``core-rtr01`` links to ``leaf-sw01`` so the topology screen has a real
    graph to render.
    """
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    store = GitStore(workspace.repo_path)
    store.write("core-rtr01", CORE_CONFIG)
    store.write("leaf-sw01", LEAF_CONFIG)
    store.write("edge-fw01", FW_CONFIG)
    store.write_facts(
        "core-rtr01",
        _facts_json(
            "Cisco",
            [
                _neighbor("Gi0/1", "leaf-sw01", "Gi0/1"),
                _neighbor("Gi0/0", "edge-fw01", "port1"),
            ],
        ),
    )
    store.write_facts("leaf-sw01", _facts_json("Cisco", [_neighbor("Gi0/1", "core-rtr01", "Gi0/1")]))
    store.write_facts("edge-fw01", _facts_json("Fortinet", [_neighbor("port1", "core-rtr01", "Gi0/0")]))
    store.commit("snapshot: tui fixture")

    conn = catalog.open_db(workspace.db_path)
    try:
        for name, vendor, site, model in [
            ("core-rtr01", "Cisco", "dc1", "C2960X"),
            ("leaf-sw01", "Cisco", "dc1", "C2960X"),
            ("edge-fw01", "Fortinet", "dc2", "FG-100F"),
        ]:
            catalog.upsert_device(
                conn,
                Device(
                    name=name,
                    host="10.0.0.1",
                    platform="cisco_ios",
                    creds="main",
                    site=site,
                ),
                DeviceFacts(hostname=name, vendor=vendor, model=model, os_version="15.2"),
                git_commit=store.head(),
                ts="2026-01-01T00:00:00Z",
            )
        for device, vlan_list in [
            (
                "core-rtr01",
                [
                    Vlan(vlan_id=10, name="SERVERS", status="active", interfaces=["Gi0/3"]),
                    Vlan(vlan_id=20, name="DMZ", status="active", interfaces=["Gi0/0"]),
                ],
            ),
            (
                "leaf-sw01",
                [Vlan(vlan_id=10, name="SERVERS", status="active", interfaces=["Gi0/3"])],
            ),
        ]:
            catalog.upsert_vlans(
                conn,
                device,
                vlan_list,
                git_commit=store.head(),
                ts="2026-01-01T00:00:00Z",
            )
        for snapshot_id, device, ts, outcome, error in [
            ("s1", "core-rtr01", "2026-01-01T00:00:00Z", "ok", None),
            ("s2", "core-rtr01", "2026-01-02T00:00:00Z", "ok", None),
            ("s3", "edge-fw01", "2026-01-03T00:00:00Z", "failed", "boom"),
        ]:
            catalog.record_index(
                conn,
                snapshot_id=snapshot_id,
                device=device,
                ts=ts,
                git_commit="abc",
                outcome=outcome,
                error=error,
            )
    finally:
        conn.close()
    return workspace


async def _screenshot(
    app: NetExploreApp, screen: str | None = None, *, size: tuple[int, int] = (120, 44)
) -> str:
    """Drive ``app`` to ``screen`` (or the initial one) and return its SVG shot."""
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        if screen is not None:
            await app.switch_screen(screen)
            await pilot.pause()
        shot = app.export_screenshot(simplify=True)
        assert shot.startswith("<svg")  # a real screenshot was produced
        return shot


def test_tui_command_registered_in_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "tui" in result.stdout


def test_tui_command_help_lists_home_option() -> None:
    result = runner.invoke(app, ["tui", "--help"])
    assert result.exit_code == 0
    assert "--home" in result.stdout


def test_dashboard_screenshot_renders_summary(tmp_path: Path) -> None:
    shot = asyncio.run(_screenshot(NetExploreApp(workspace=_make_workspace(tmp_path))))
    for token in ("Dashboard", "Devices", "VLANs", "Topology", "Snapshots", "Snapshots"):
        assert token in shot
    assert "core-rtr01" in shot  # stats-table device row
    assert "3" in shot  # snapshot total in the stats table


def test_topology_screenshot_renders_graph(tmp_path: Path) -> None:
    app = NetExploreApp(workspace=_make_workspace(tmp_path))
    shot = asyncio.run(_screenshot(app, "topology"))
    assert "Topology" in shot
    for name in ("core-rtr01", "leaf-sw01", "edge-fw01"):
        assert name in shot
    assert "+-" in shot  # ASCII device-box border
    assert "|" in shot


def test_all_screens_render_real_data(tmp_path: Path) -> None:
    app = NetExploreApp(workspace=_make_workspace(tmp_path))
    checks = {
        "dashboard": ("Dashboard", "core-rtr01"),
        "devices": ("Devices", "C2960X"),
        "vlans": ("VLANs", "SERVERS"),
        "topology": ("Topology", "leaf-sw01"),
        "snapshots": ("Snapshots", "snapshot:"),
        "configs": ("Configs", "hostname"),
    }

    async def run() -> None:
        async with app.run_test(size=(120, 44)) as pilot:
            for screen, (title, data_token) in checks.items():
                await app.switch_screen(screen)
                await pilot.pause()
                shot = app.export_screenshot(simplify=True)
                assert title in shot, f"{screen}: page title missing"
                assert data_token in shot, f"{screen}: data token {data_token!r} missing"
                assert "netexplore" in shot  # sidebar brand

    asyncio.run(run())


def test_single_key_navigation(tmp_path: Path) -> None:
    app = NetExploreApp(workspace=_make_workspace(tmp_path))

    async def run() -> None:
        async with app.run_test(size=(120, 44)) as pilot:
            await pilot.press("c")
            await pilot.pause()
            assert isinstance(app.screen, type(app.get_screen("configs")))
            await pilot.press("t")
            await pilot.pause()
            shot = app.export_screenshot(simplify=True)
            assert "Topology" in shot

    asyncio.run(run())


def test_empty_workspace_shows_hints_everywhere(tmp_path: Path) -> None:
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    GitStore(workspace.repo_path).init_if_needed()
    app = NetExploreApp(workspace=workspace)

    async def run() -> None:
        async with app.run_test(size=(120, 44)) as pilot:
            await pilot.pause()
            shot = app.export_screenshot(simplify=True)
            assert "snapshot" in shot
            assert "--all" in shot
            assert "first" in shot
            for screen in ("devices", "vlans", "topology", "snapshots", "configs"):
                await app.switch_screen(screen)
                await pilot.pause()
                shot = app.export_screenshot(simplify=True)
                assert "snapshot" in shot, f"{screen}: hint missing"

    asyncio.run(run())
