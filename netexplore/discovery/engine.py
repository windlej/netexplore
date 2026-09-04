"""Topology discovery from stored snapshot facts (M6).

The discovery engine is snapshot-driven: it never touches live devices. It
reads each device's ``.facts.json`` sidecar from the git snapshot store, maps
the CDP/LLDP ``neighbors`` entries onto the known device set, and builds an
undirected :class:`Topology` graph whose nodes carry vendor/site metadata from
the SQLite catalog. The graph is then persisted into the catalog so every
later ``netexplore topology`` run is a pure query.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from netexplore.config.settings import Workspace
from netexplore.platforms.types import Neighbor
from netexplore.render.graph import Topology, TopologyEdge, TopologyNode
from netexplore.snapshot.git_store import GitStore
from netexplore.store import catalog

Metadata = dict[str, tuple[str | None, str | None]]


@dataclass
class DiscoveryEngine:
    """Build and persist the topology graph from stored snapshot facts."""

    workspace: Workspace

    def discover(self) -> Topology:
        """Compute the topology graph from the stored facts sidecars."""
        neighbor_map = self._load_neighbor_map()
        return build_graph(neighbor_map, self._device_metadata())

    def store(self, topology: Topology) -> None:
        """Persist ``topology`` into the catalog for query-time rendering."""
        conn = catalog.open_db(self.workspace.db_path)
        try:
            catalog.replace_topology(conn, topology)
        finally:
            conn.close()

    def catalog_topology(self) -> Topology | None:
        """Load the stored topology, or None when the catalog has none yet."""
        conn = catalog.open_db(self.workspace.db_path)
        try:
            node_rows = catalog.topology_nodes_rows(conn)
            edge_rows = catalog.topology_edges_rows(conn)
        finally:
            conn.close()
        if not node_rows:
            return None
        nodes = [
            TopologyNode(device=row["device"], vendor=row["vendor"], site=row["site"])
            for row in node_rows
        ]
        edges = [
            TopologyEdge(
                source=row["source"],
                source_port=row["source_port"],
                target=row["target"],
                target_port=row["target_port"],
            )
            for row in edge_rows
        ]
        return Topology.from_stored(nodes, edges)

    def topology(self) -> Topology:
        """Return the catalog topology, recomputing and storing it when absent."""
        existing = self.catalog_topology()
        if existing is None:
            existing = self.discover()
            self.store(existing)
        return existing

    def _load_neighbor_map(self) -> dict[str, list[Neighbor]]:
        """Read each device's stored neighbors grouped by device name."""
        store = GitStore(self.workspace.repo_path)
        result: dict[str, list[Neighbor]] = {}
        for device in store.list_facts_devices():
            raw = store.read_facts(device)
            if raw is None:
                continue
            neighbors = raw.get("neighbors")
            if not isinstance(neighbors, list):
                continue
            parsed: list[Neighbor] = []
            for entry in neighbors:
                if not isinstance(entry, dict):
                    continue
                neighbor = _neighbor_from(entry)
                if neighbor is not None:
                    parsed.append(neighbor)
            if parsed:
                result[device] = parsed
        return result

    def _device_metadata(self) -> Metadata:
        """Return device -> (vendor, site) from catalog rows, then facts."""
        conn = catalog.open_db(self.workspace.db_path)
        try:
            rows = catalog.device_rows(conn)
        finally:
            conn.close()
        meta = {row["name"]: (row["vendor"], row["site"]) for row in rows}
        store = GitStore(self.workspace.repo_path)
        for device in store.list_facts_devices():
            if device in meta:
                continue
            raw = store.read_facts(device)
            facts = raw.get("facts") if isinstance(raw, dict) else None
            vendor = None
            if isinstance(facts, dict):
                vendor = facts.get("vendor")
            meta[device] = (str(vendor) if vendor is not None else None, None)
        return meta


def build_graph(neighbor_map: dict[str, list[Neighbor]], metadata: Metadata) -> Topology:
    """Build an undirected device graph from neighbor data.

    Edges are only drawn between *known* devices (present in ``metadata``);
    self-references and references to unmanaged/unknown devices are dropped,
    and duplicate undirected pairs are merged.
    """
    topology = Topology()
    for name, (vendor, site) in sorted(metadata.items()):
        topology.add_node(name, vendor=vendor, site=site)
    for device in sorted(metadata):
        for neighbor in neighbor_map.get(device, []):
            target = neighbor.remote_device.strip()
            if target == device or target not in metadata:
                continue
            topology.add_edge(device, neighbor.local_int, target, neighbor.remote_int)
    return topology


def _neighbor_from(entry: dict[str, Any]) -> Neighbor | None:
    """Coerce a stored neighbor dict into a :class:`Neighbor`."""
    remote = entry.get("remote_device")
    if not isinstance(remote, str) or not remote.strip():
        return None
    local = entry.get("local_int")
    remote_int = entry.get("remote_int")
    protocol = entry.get("protocol")
    return Neighbor(
        local_int=local if isinstance(local, str) else "",
        remote_device=remote.strip(),
        remote_int=remote_int if isinstance(remote_int, str) else None,
        protocol=protocol if isinstance(protocol, str) else "LLDP",
    )
