"""SQLite catalog of devices, VLANs, snapshot index, and topology.

The catalog is a queryable *view* over the same workspace database that
:mod:`netexplore.snapshot.snapshots_db` writes the historical snapshot index
into. It is populated by the snapshot engine from each run's
:class:`CollectedState` (``driver.collect`` output) and :class:`SnapshotRecord`
rows, giving the ``vlans`` and ``history`` CLI commands a fast query surface
without re-parsing stored configs. The discovery engine additionally stores
the device graph so ``netexplore topology`` is a pure-query command.

Four tables are maintained:

  * ``devices``         - one row per inventory device, refreshed each snapshot,
  * ``vlans``           - the per-device VLAN catalogue (latest run replaces),
  * ``snapshot_index``  - a mirror of the append-only snapshot history,
  * ``topology_nodes``/``topology_edges`` - the discovered device graph.

SQLite is used via the standard library (``sqlite3``) so no new dependency is
introduced, matching the ``Workspace.db_path`` design.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from netexplore.inventory.models import Device
from netexplore.platforms.types import DeviceFacts, Vlan
from netexplore.render.graph import Topology

SCHEMA = """\
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    vendor TEXT,
    model TEXT,
    os_version TEXT,
    hostname TEXT,
    site TEXT,
    role TEXT,
    tags TEXT,
    last_seen TEXT,
    git_commit TEXT
);
CREATE TABLE IF NOT EXISTS vlans (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    device TEXT NOT NULL,
    vlan_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    status TEXT,
    interfaces TEXT,
    ts TEXT,
    git_commit TEXT,
    UNIQUE (device, vlan_id)
);
CREATE TABLE IF NOT EXISTS snapshot_index (
    id TEXT NOT NULL PRIMARY KEY,
    device TEXT NOT NULL,
    ts TEXT NOT NULL,
    git_commit TEXT,
    outcome TEXT NOT NULL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS topology_nodes (
    device TEXT NOT NULL PRIMARY KEY,
    vendor TEXT,
    site TEXT
);
CREATE TABLE IF NOT EXISTS topology_edges (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_port TEXT,
    target TEXT NOT NULL,
    target_port TEXT
);
CREATE INDEX IF NOT EXISTS idx_vlans_device ON vlans (device);
CREATE INDEX IF NOT EXISTS idx_snapshot_index_device_ts ON snapshot_index (device, ts);
CREATE INDEX IF NOT EXISTS idx_devices_site ON devices (site);
"""


class CatalogError(RuntimeError):
    """Raised when the catalog cannot be opened or written."""


def open_db(db_path: str | Path) -> sqlite3.Connection:
    """Open (creating if needed) the catalog database.
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create any missing catalog tables on an already-open connection.

    The snapshot engine opens the workspace database once (via
    ``snapshots_db``) and reuses that single connection for both the snapshot
    index and the catalog, so the catalog schema must be ensured on it too.
    """
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)


# ---------------------------------------------------------------------------
# Population (called by the snapshot engine)
# ---------------------------------------------------------------------------


def upsert_device(
    conn: sqlite3.Connection,
    device: Device,
    facts: DeviceFacts | None,
    *,
    git_commit: str | None,
    ts: str,
) -> None:
    """Insert or refresh the catalog row for an inventory device."""
    try:
        conn.execute(
            """
            INSERT INTO devices (
                name, vendor, model, os_version, hostname,
                site, role, tags, last_seen, git_commit
            ) VALUES (
                :name, :vendor, :model, :os_version, :hostname,
                :site, :role, :tags, :last_seen, :git_commit
            )
            ON CONFLICT(name) DO UPDATE SET
                vendor = excluded.vendor,
                model = excluded.model,
                os_version = excluded.os_version,
                hostname = excluded.hostname,
                site = excluded.site,
                role = excluded.role,
                tags = excluded.tags,
                last_seen = excluded.last_seen,
                git_commit = excluded.git_commit
            """,
            {
                "name": device.name,
                "vendor": facts.vendor if facts else None,
                "model": facts.model if facts else None,
                "os_version": facts.os_version if facts else None,
                "hostname": facts.hostname if facts else None,
                "site": device.site,
                "role": device.role,
                "tags": json.dumps(device.tags),
                "last_seen": ts,
                "git_commit": git_commit,
            },
        )
        conn.commit()
    except sqlite3.Error as exc:
        raise CatalogError(f"failed to upsert device: {exc}") from exc


def upsert_vlans(
    conn: sqlite3.Connection,
    device: Device | str,
    vlans: Sequence[Vlan],
    *,
    git_commit: str | None,
    ts: str,
) -> None:
    """Replace the VLAN catalogue for a device with the latest collection."""
    name = device if isinstance(device, str) else device.name
    try:
        conn.execute("DELETE FROM vlans WHERE device = ?", (name,))
        for vlan in vlans:
            conn.execute(
                "INSERT INTO vlans (device, vlan_id, name, status, interfaces, ts, git_commit) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    name,
                    vlan.vlan_id,
                    vlan.name,
                    vlan.status,
                    json.dumps(vlan.interfaces),
                    ts,
                    git_commit,
                ),
            )
        conn.commit()
    except sqlite3.Error as exc:
        raise CatalogError(f"failed to upsert vlans: {exc}") from exc


def record_index(
    conn: sqlite3.Connection,
    *,
    snapshot_id: str,
    device: str,
    ts: str,
    git_commit: str | None,
    outcome: str,
    error: str | None,
) -> None:
    """Append one row to the ``snapshot_index`` table."""
    try:
        conn.execute(
            "INSERT INTO snapshot_index (id, device, ts, git_commit, outcome, error) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (snapshot_id, device, ts, git_commit, outcome, error),
        )
        conn.commit()
    except sqlite3.Error as exc:
        raise CatalogError(f"failed to record snapshot index: {exc}") from exc


# ---------------------------------------------------------------------------
# Queries (used by the CLI)
# ---------------------------------------------------------------------------


def device_rows(
    conn: sqlite3.Connection, site: str | None = None
) -> list[dict[str, Any]]:
    """Return catalogued devices (optionally filtered to a site), by name."""
    if site is None:
        rows = conn.execute(
            "SELECT name, vendor, model, os_version, hostname, site, role, tags, "
            "last_seen, git_commit FROM devices ORDER BY name"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT name, vendor, model, os_version, hostname, site, role, tags, "
            "last_seen, git_commit FROM devices WHERE site = ? ORDER BY name",
            (site,),
        ).fetchall()
    return [dict(r) for r in rows]


def vlan_rows(conn: sqlite3.Connection, device: str) -> list[dict[str, Any]]:
    """Return the latest VLAN catalogue for a device, ordered by VLAN ID."""
    rows = conn.execute(
        "SELECT device, vlan_id, name, status, interfaces, git_commit "
        "FROM vlans WHERE device = ? ORDER BY vlan_id",
        (device,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["interfaces"] = ", ".join(json.loads(item["interfaces"] or "[]"))
        result.append(item)
    return result


def snapshot_index_rows(
    conn: sqlite3.Connection, device: str | None = None
) -> list[dict[str, Any]]:
    """Return snapshot history rows, optionally filtered to one device."""
    if device is None:
        rows = conn.execute(
            "SELECT id, device, ts, git_commit, outcome, error "
            "FROM snapshot_index ORDER BY ts DESC, device"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, device, ts, git_commit, outcome, error "
            "FROM snapshot_index WHERE device = ? ORDER BY ts DESC",
            (device,),
        ).fetchall()
    return [dict(r) for r in rows]


def snapshot_index_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return snapshot-outcome counts from the catalog index.

    The result has three keys: ``total`` (all recorded snapshots),
    ``by_outcome`` (count per outcome), and ``by_device`` (per-device
    ``ok``/``failed``/``total`` breakdown, ordered by device name).
    """
    outcome_rows = conn.execute(
        "SELECT outcome, COUNT(*) AS count FROM snapshot_index "
        "GROUP BY outcome ORDER BY outcome"
    ).fetchall()
    by_outcome = {r["outcome"]: r["count"] for r in outcome_rows}
    device_rows_: Sequence[sqlite3.Row] = conn.execute(
        "SELECT device, "
        "SUM(CASE WHEN outcome = 'ok' THEN 1 ELSE 0 END) AS ok, "
        "SUM(CASE WHEN outcome = 'failed' THEN 1 ELSE 0 END) AS failed, "
        "COUNT(*) AS total FROM snapshot_index GROUP BY device ORDER BY device"
    ).fetchall()
    return {
        "total": sum(by_outcome.values()),
        "by_outcome": by_outcome,
        "by_device": [
            {"device": r["device"], "ok": r["ok"], "failed": r["failed"], "total": r["total"]}
            for r in device_rows_
        ],
    }


def replace_topology(conn: sqlite3.Connection, topology: Topology) -> None:
    """Replace the stored device graph with ``topology`` (nodes + edges).

    The whole graph is swapped on each discovery run, mirroring the
    destructive-replace behaviour of :func:`upsert_vlans`.
    """
    try:
        conn.execute("DELETE FROM topology_edges")
        conn.execute("DELETE FROM topology_nodes")
        for name, node in sorted(topology.nodes.items()):
            conn.execute(
                "INSERT INTO topology_nodes (device, vendor, site) VALUES (?, ?, ?)",
                (name, node.vendor, node.site),
            )
        for edge in topology.edges:
            conn.execute(
                "INSERT INTO topology_edges (source, source_port, target, target_port) "
                "VALUES (?, ?, ?, ?)",
                (edge.source, edge.source_port, edge.target, edge.target_port),
            )
        conn.commit()
    except sqlite3.Error as exc:
        raise CatalogError(f"failed to replace topology: {exc}") from exc


def topology_nodes_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return the stored topology nodes, ordered by device name."""
    rows = conn.execute(
        "SELECT device, vendor, site FROM topology_nodes ORDER BY device"
    ).fetchall()
    return [dict(r) for r in rows]


def topology_edges_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return the stored topology edges."""
    rows = conn.execute(
        "SELECT source, source_port, target, target_port FROM topology_edges "
        "ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]
