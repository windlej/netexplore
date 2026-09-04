"""Tests for the SQLite catalog: schema, population, and queries."""

from __future__ import annotations

from pathlib import Path

from netexplore.inventory.models import Device
from netexplore.platforms.types import DeviceFacts, Vlan
from netexplore.store import catalog


def _conn(tmp_path: Path):
    return catalog.open_db(tmp_path / "netexplore.db")


def test_catalog_schema_created(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        conn.close()
    assert {
        "devices",
        "vlans",
        "snapshot_index",
        "topology_nodes",
        "topology_edges",
    } <= tables


def test_upsert_device_insert_and_refresh(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        dev = Device(name="core-rtr01", host="10.0.0.1", platform="cisco_ios", creds="main")
        facts = DeviceFacts(
            hostname="core-rtr01", vendor="Cisco", model="C2960X", os_version="15.2"
        )
        catalog.upsert_device(conn, dev, facts, git_commit="aaa", ts="2026-01-01T00:00:00Z")
        catalog.upsert_device(conn, dev, facts, git_commit="bbb", ts="2026-01-02T00:00:00Z")

        rows = catalog.device_rows(conn)
        assert len(rows) == 1
        assert rows[0]["name"] == "core-rtr01"
        assert rows[0]["vendor"] == "Cisco"
        assert rows[0]["git_commit"] == "bbb"
        assert rows[0]["last_seen"] == "2026-01-02T00:00:00Z"
    finally:
        conn.close()


def test_device_rows_filters_by_site(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        for name, site, role in [
            ("core-rtr01", "dc1", "core"),
            ("edge-fw01", "dc1", "firewall"),
            ("leaf-sw01", "dc2", "access"),
        ]:
            catalog.upsert_device(
                conn,
                Device(name=name, host="10.0.0.1", platform="cisco_ios", creds="main", site=site, role=role),
                DeviceFacts(hostname=name, vendor="Cisco", model="C2960X", os_version="15.2"),
                git_commit="abc",
                ts="2026-01-01T00:00:00Z",
            )

        dc1 = catalog.device_rows(conn, site="dc1")
        assert {r["name"] for r in dc1} == {"core-rtr01", "edge-fw01"}
        assert all(r["site"] == "dc1" for r in dc1)
        assert dc1[0]["role"] == "core"  # firewalls sort after core-rtr01

        assert catalog.device_rows(conn, site="no-such-site") == []
        assert {r["name"] for r in catalog.device_rows(conn)} == {
            "core-rtr01",
            "edge-fw01",
            "leaf-sw01",
        }
    finally:
        conn.close()


def test_snapshot_index_stats_groups_by_outcome_and_device(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        catalog.record_index(
            conn,
            snapshot_id="s1",
            device="core-rtr01",
            ts="2026-01-01T00:00:00Z",
            git_commit="abc",
            outcome="ok",
            error=None,
        )
        catalog.record_index(
            conn,
            snapshot_id="s2",
            device="core-rtr01",
            ts="2026-01-02T00:00:00Z",
            git_commit="def",
            outcome="ok",
            error=None,
        )
        catalog.record_index(
            conn,
            snapshot_id="s3",
            device="edge-fw01",
            ts="2026-01-03T00:00:00Z",
            git_commit="ghi",
            outcome="failed",
            error="boom",
        )

        stats = catalog.snapshot_index_stats(conn)
        assert stats["total"] == 3
        assert stats["by_outcome"] == {"ok": 2, "failed": 1}
        assert stats["by_device"] == [
            {"device": "core-rtr01", "ok": 2, "failed": 0, "total": 2},
            {"device": "edge-fw01", "ok": 0, "failed": 1, "total": 1},
        ]
    finally:
        conn.close()


def test_snapshot_index_stats_empty(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        stats = catalog.snapshot_index_stats(conn)
        assert stats["total"] == 0
        assert stats["by_outcome"] == {}
        assert stats["by_device"] == []
    finally:
        conn.close()


def test_vlan_rows_orders_and_renders_interfaces(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        vlans = [
            Vlan(vlan_id=20, name="DMZ", status="active", interfaces=["Gi0/5"]),
            Vlan(vlan_id=10, name="SERVERS", status="active", interfaces=["Gi0/3", "Gi0/4"]),
        ]
        catalog.upsert_vlans(conn, "core-rtr01", vlans, git_commit="abc", ts="2026-01-01T00:00:00Z")

        rows = catalog.vlan_rows(conn, "core-rtr01")
        assert [r["vlan_id"] for r in rows] == [10, 20]
        assert rows[0]["interfaces"] == "Gi0/3, Gi0/4"

        # A second run replaces the previous catalogue.
        catalog.upsert_vlans(conn, "core-rtr01", [Vlan(vlan_id=30, name="MGMT")], git_commit="def", ts="2026-01-02T00:00:00Z")
        assert [r["vlan_id"] for r in catalog.vlan_rows(conn, "core-rtr01")] == [30]

        assert catalog.vlan_rows(conn, "no-such-device") == []
    finally:
        conn.close()


def test_snapshot_index_records_and_filters(tmp_path: Path) -> None:
    conn = _conn(tmp_path)
    try:
        catalog.record_index(
            conn,
            snapshot_id="s1",
            device="core-rtr01",
            ts="2026-01-01T00:00:00Z",
            git_commit="abc",
            outcome="ok",
            error=None,
        )
        catalog.record_index(
            conn,
            snapshot_id="s2",
            device="edge-fw01",
            ts="2026-01-02T00:00:00Z",
            git_commit="def",
            outcome="failed",
            error="boom",
        )

        all_rows = catalog.snapshot_index_rows(conn)
        assert {r["id"] for r in all_rows} == {"s1", "s2"}
        one = catalog.snapshot_index_rows(conn, "edge-fw01")
        assert len(one) == 1
        assert one[0]["outcome"] == "failed"
        assert one[0]["error"] == "boom"
    finally:
        conn.close()
