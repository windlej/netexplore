"""SQLite catalog: devices, VLANs, and snapshot index (M4)."""

from __future__ import annotations

from netexplore.store.catalog import (
    CatalogError,
    device_rows,
    ensure_schema,
    open_db,
    record_index,
    snapshot_index_rows,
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
    "snapshot_index_rows",
    "upsert_device",
    "upsert_vlans",
    "vlan_rows",
]
