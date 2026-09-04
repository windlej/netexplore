"""SQLite catalog: devices, VLANs, snapshot index, and topology (M4/M6)."""

from __future__ import annotations

from netexplore.store.catalog import (
    CatalogError,
    device_rows,
    ensure_schema,
    open_db,
    record_index,
    replace_topology,
    snapshot_index_rows,
    topology_edges_rows,
    topology_nodes_rows,
    upsert_device,
    upsert_vlans,
    vlan_rows,
)

__all__ = [
    "CatalogError",
    "device_rows",
    "ensure_schema",
    "open_db",
    "record_index",
    "replace_topology",
    "snapshot_index_rows",
    "topology_edges_rows",
    "topology_nodes_rows",
    "upsert_device",
    "upsert_vlans",
    "vlan_rows",
]
