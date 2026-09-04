"""Tests for topology discovery (M6): graph build, layout, ASCII, list, export.

The discovery engine reads ``.facts.json`` sidecars from the git snapshot
store and persists the built graph into the catalog, so the topology tests
exercise both paths with a fake 4-device workspace.
"""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from netexplore.cli.main import app
from netexplore.config.settings import Workspace
from netexplore.discovery import build_graph
from netexplore.discovery.engine import DiscoveryEngine
from netexplore.inventory.models import Device
from netexplore.platforms.types import DeviceFacts, Neighbor
from netexplore.render.ascii import render_ascii
from netexplore.render.excalidraw import to_excalidraw, to_excalidraw_json
from netexplore.render.graph import Topology
from netexplore.render.layout import layered_layout
from netexplore.render.listfmt import edge_list_lines
from netexplore.snapshot.git_store import GitStore
from netexplore.store import catalog

runner = CliRunner()


def _neighbor(local: str, remote: str, remote_int: str | None = None) -> Neighbor:
    return Neighbor(local_int=local, remote_device=remote, remote_int=remote_int)


def _facts_json(vendor: str, neighbors: list[Neighbor]) -> str:
    return json.dumps(
        {
            "facts": {"hostname": "dev", "vendor": vendor},
            "neighbors": [n.__dict__ for n in neighbors],
        }
    )


def _make_workspace(tmp_path: Path) -> Workspace:
    """4 devices: core-rtr01 connects to leaf-sw01/02 and edge-fw01.

    ``dangling-sw`` has neighbors referencing an unmanaged device, and a
    self-reference, so discovery must drop both. Device catalog rows carry the
    vendor/site metadata discovery merges onto the graph nodes.
    """
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    store = GitStore(workspace.repo_path)
    store.write_facts(
        "core-rtr01",
        _facts_json(
            "Cisco",
            [
                _neighbor("Gi0/1", "leaf-sw01", "Gi0/1"),
                _neighbor("Gi0/2", "leaf-sw02", "Gi0/1"),
                _neighbor("Gi0/3", "edge-fw01", "port3"),
            ],
        ),
    )
    store.write_facts(
        "leaf-sw01", _facts_json("Cisco", [_neighbor("Gi0/1", "core-rtr01", "Gi0/1")])
    )
    store.write_facts(
        "leaf-sw02", _facts_json("Cisco", [_neighbor("Gi0/1", "core-rtr01", "Gi0/2")])
    )
    store.write_facts(
        "edge-fw01", _facts_json("Fortinet", [_neighbor("port3", "core-rtr01", "Gi0/3")])
    )
    store.write_facts(
        "dangling-sw",
        _facts_json("Extreme", [_neighbor("Gi0/0", "dangling-sw"), _neighbor("Gi0/1", "unmanaged-core", "Gi0/0")]),
    )
    store.commit("snapshot: topology fixture")

    conn = catalog.open_db(workspace.db_path)
    try:
        for name, vendor, site in [
            ("core-rtr01", "Cisco", "dc1"),
            ("leaf-sw01", "Cisco", "dc1"),
            ("leaf-sw02", "Cisco", "dc1"),
            ("edge-fw01", "Fortinet", "dc1"),
            ("dangling-sw", "Extreme", "dc1"),
        ]:
            catalog.upsert_device(
                conn,
                Device(name=name, host="10.0.0.1", platform="cisco_ios", creds="main", site=site),
                DeviceFacts(hostname=name, vendor=vendor),
                git_commit=store.head(),
                ts="2026-01-01T00:00:00Z",
            )
    finally:
        conn.close()
    return workspace


def _four_node_chain() -> Topology:
    topology = Topology()
    for name in ("a", "b", "c", "d"):
        topology.add_node(name, vendor="Cisco", site="dc1")
    topology.add_edge("a", "Gi0/1", "b", "Eth1/1")
    topology.add_edge("b", "Eth1/2", "c", "Gi0/2")
    topology.add_edge("c", "Gi0/3", "d", "Gi0/3")
    return topology


# ---------------------------------------------------------------------------
# graph build (from fake neighbor data)
# ---------------------------------------------------------------------------


def test_build_graph_drops_self_and_unknown_neighbors() -> None:
    neighbor_map = {
        "core": [
            _neighbor("Gi0/0", "leaf1", "Eth1/1"),
            _neighbor("Gi0/1", "core"),
            _neighbor("Gi0/2", "no-such-device"),
        ],
        "leaf1": [_neighbor("Eth1/1", "core", "Gi0/0")],
    }
    metadata = {"core": ("Cisco", "dc1"), "leaf1": ("Cisco", "dc1")}
    graph = build_graph(neighbor_map, metadata)

    assert sorted(graph.nodes) == ["core", "leaf1"]
    assert [edge.source for edge in graph.edges] == ["core"]
    assert [edge.target for edge in graph.edges] == ["leaf1"]
    edge = graph.edges[0]
    assert edge.source_port == "Gi0/0"
    assert edge.target_port == "Eth1/1"


def test_build_graph_deduplicates_undirected_links() -> None:
    neighbor_map = {
        "core": [_neighbor("Gi0/0", "leaf", "Eth1/1")],
        "leaf": [_neighbor("Eth1/1", "core", "Gi0/0")],
    }
    metadata = {"core": (None, None), "leaf": (None, None)}
    graph = build_graph(neighbor_map, metadata)
    assert len(graph.edges) == 1


def test_build_graph_merges_node_metadata() -> None:
    neighbor_map = {"core": [_neighbor("Gi0/0", "leaf", "Eth1/1")]}
    metadata = {
        "core": ("Cisco", "dc1"),
        "leaf": ("Cisco", "dc1"),
    }
    graph = build_graph(neighbor_map, metadata)
    assert graph.nodes["core"].vendor == "Cisco"
    assert graph.nodes["core"].site == "dc1"
    assert graph.nodes["leaf"].site == "dc1"


def test_discovery_engine_loads_facts_sidecars(tmp_path: Path) -> None:
    engine = DiscoveryEngine(_make_workspace(tmp_path))
    graph = engine.discover()

    assert sorted(graph.nodes) == sorted(
        ["core-rtr01", "leaf-sw01", "leaf-sw02", "edge-fw01", "dangling-sw"]
    )
    assert {(e.source, e.target) for e in graph.edges} == {
        ("core-rtr01", "leaf-sw01"),
        ("core-rtr01", "leaf-sw02"),
        ("core-rtr01", "edge-fw01"),
    }
    linked = sorted(graph.neighbors("core-rtr01"))
    assert linked == ["edge-fw01", "leaf-sw01", "leaf-sw02"]
    # The self-loops and the unmanaged device never became edges or nodes.
    assert "unmanaged-core" not in graph.nodes
    assert graph.nodes["core-rtr01"].vendor == "Cisco"
    assert graph.nodes["edge-fw01"].site == "dc1"
    assert graph.nodes["dangling-sw"].vendor == "Extreme"


def test_discovery_engine_stores_and_reloads_from_catalog(tmp_path: Path) -> None:
    engine = DiscoveryEngine(_make_workspace(tmp_path))
    graph = engine.discover()
    engine.store(graph)

    stored = engine.catalog_topology()
    assert stored is not None
    assert sorted(stored.nodes) == sorted(graph.nodes)
    assert len(stored.edges) == len(graph.edges)
    edge_by_target = {e.target: e for e in stored.edges}
    assert edge_by_target["leaf-sw01"].source_port == "Gi0/1"
    assert edge_by_target["leaf-sw01"].target_port == "Gi0/1"

    # topology() prefers the stored catalog graph over re-discovery.
    assert engine.topology().nodes == stored.nodes


# ---------------------------------------------------------------------------
# layered layout
# ---------------------------------------------------------------------------


def test_layered_layout_chain_assigns_distances() -> None:
    layout = layered_layout(_four_node_chain())
    assert layout == {"a": (0, 0), "b": (1, 0), "c": (2, 0), "d": (3, 0)}


def test_layered_layout_root_changes_root_layer() -> None:
    layout = layered_layout(_four_node_chain(), root="b")
    assert layout["b"] == (0, 0)
    assert layout["a"][0] == 1
    assert layout["c"][0] == 1
    assert layout["d"][0] == 2


def test_layered_layout_star_orders_within_layer() -> None:
    topology = Topology()
    for name in ("core-rtr01", "leaf-sw01", "leaf-sw02", "edge-fw01"):
        topology.add_node(name, vendor="Cisco")
    topology.add_edge("core-rtr01", "Gi0/1", "leaf-sw01", None)
    topology.add_edge("core-rtr01", "Gi0/2", "leaf-sw02", None)
    topology.add_edge("core-rtr01", "Gi0/3", "edge-fw01", None)

    layout = layered_layout(topology)
    assert layout["core-rtr01"] == (0, 0)
    assert {layout[name][0] for name in ("leaf-sw01", "leaf-sw02", "edge-fw01")} == {1}
    orders = [layout[name][1] for name in ("edge-fw01", "leaf-sw01", "leaf-sw02")]
    assert orders == sorted(orders)


def test_layered_layout_empty_topology() -> None:
    assert layered_layout(Topology()) == {}


# ---------------------------------------------------------------------------
# ASCII renderer
# ---------------------------------------------------------------------------


def test_render_ascii_chain_is_deterministic() -> None:
    expected = (
        "+-------+     +-------+     +-------+     +-------+\n"
        "|   a   ├─────┤   b   ├─────┤   c   ├─────┤   d   |\n"
        "| Cisco |     | Cisco |     | Cisco |     | Cisco |\n"
        "+-------+     +-------+     +-------+     +-------+"
    )
    topology = _four_node_chain()
    assert render_ascii(topology, layered_layout(topology)) == expected
    assert render_ascii(topology, layered_layout(topology)) == expected


def test_render_ascii_star_contains_boxes_and_bus() -> None:
    topology = Topology()
    for name in ("core-rtr01", "leaf-sw01", "leaf-sw02", "edge-fw01"):
        topology.add_node(name, vendor="Cisco")
    topology.add_edge("core-rtr01", "Gi0/1", "leaf-sw01", None)
    topology.add_edge("core-rtr01", "Gi0/2", "leaf-sw02", None)
    topology.add_edge("core-rtr01", "Gi0/3", "edge-fw01", None)

    output = render_ascii(topology, layered_layout(topology))
    assert "+------------+" in output
    assert "core-rtr01" in output
    assert "edge-fw01" in output
    assert any("├" in line and "─" in line for line in output.splitlines())


def test_render_ascii_has_same_output_twice_for_same_graph() -> None:
    topology = _four_node_chain()
    layout = layered_layout(topology)
    assert render_ascii(topology, layout) == render_ascii(topology, layout)


# ---------------------------------------------------------------------------
# edge list (--format list)
# ---------------------------------------------------------------------------


def test_edge_list_lines_asymmetric_ports() -> None:
    topology = _four_node_chain()
    lines = edge_list_lines(topology)
    assert lines == [
        "a -- Gi0/1:Eth1/1 -- b",
        "b -- Eth1/2:Gi0/2 -- c",
        "c -- Gi0/3 -- d",
    ]


def test_edge_list_lines_missing_ports() -> None:
    topology = Topology()
    topology.add_node("core-rtr01")
    topology.add_node("edge-fw01")
    topology.add_edge("core-rtr01", "Gi0/3", "edge-fw01", None)
    assert edge_list_lines(topology) == ["core-rtr01 -- Gi0/3:- -- edge-fw01"]


# ---------------------------------------------------------------------------
# excalidraw export
# ---------------------------------------------------------------------------


def test_to_excalidraw_structure() -> None:
    doc = to_excalidraw(_four_node_chain(), layered_layout(_four_node_chain()))
    assert doc["type"] == "excalidraw"
    types = [element["type"] for element in doc["elements"]]
    assert types.count("rectangle") == 4
    assert types.count("text") == 4
    assert types.count("arrow") == 3
    ids = {element["id"] for element in doc["elements"]}
    assert ids == {
        "node-a",
        "node-b",
        "node-c",
        "node-d",
        "text-a",
        "text-b",
        "text-c",
        "text-d",
        "edge-0",
        "edge-1",
        "edge-2",
    }
    coords = {element["id"]: (element["x"], element["y"]) for element in doc["elements"] if element["type"] == "rectangle"}
    assert coords["node-a"] != coords["node-b"]


def test_to_excalidraw_json_is_valid_and_deterministic() -> None:
    topology = _four_node_chain()
    first = json.loads(to_excalidraw_json(topology))
    second = json.loads(to_excalidraw_json(topology))
    assert first == second
    assert len(first["elements"]) == 11


# ---------------------------------------------------------------------------
# CLI: topology + export excalidraw
# ---------------------------------------------------------------------------


def test_topology_ascii_command(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(app, ["topology", "--home", str(workspace.home)])
    assert result.exit_code == 0
    out = result.stdout
    assert "core-rtr01" in out
    assert "leaf-sw01" in out
    assert "edge-fw01" in out
    assert "+-" in out


def test_topology_list_command(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["topology", "--format", "list", "--home", str(workspace.home)]
    )
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    assert any(line.startswith("core-rtr01 -- ") for line in lines)
    assert " -- " in "\n".join(lines)
    # --format list escopes the discovery graph but skips dangling nodes.
    assert not any("dangling-sw --" in line for line in lines)
    assert not any("unmanaged-core" in line for line in lines)


def test_topology_device_subgraph(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["topology", "--device", "edge-fw01", "--home", str(workspace.home)]
    )
    assert result.exit_code == 0
    out = result.stdout
    assert "edge-fw01" in out
    assert "core-rtr01" in out
    # Isolated device is outside edge-fw01's connected component.
    assert "dangling-sw" not in out


def test_topology_unknown_device_fails(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["topology", "--device", "ghost", "--home", str(workspace.home)]
    )
    assert result.exit_code == 1
    assert "no topology found" in result.stderr


def test_topology_invalid_format_fails(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    result = runner.invoke(
        app, ["topology", "--format", "dot", "--home", str(workspace.home)]
    )
    assert result.exit_code == 2
    assert "invalid --format" in result.stderr


def test_topology_empty_workspace_fails(tmp_path: Path) -> None:
    workspace = Workspace(home=tmp_path / "empty")
    workspace.ensure_dirs()
    GitStore(workspace.repo_path).init_if_needed()
    result = runner.invoke(app, ["topology", "--home", str(workspace.home)])
    assert result.exit_code == 1
    assert "no topology discovered" in result.stderr


def test_export_excalidraw_writes_json(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    out_path = tmp_path / "topo.excalidraw.json"
    result = runner.invoke(
        app,
        ["export", "excalidraw", str(out_path), "--home", str(workspace.home)],
    )
    assert result.exit_code == 0
    assert f"wrote {out_path}" in result.stdout
    doc = json.loads(out_path.read_text(encoding="utf-8"))
    assert doc["type"] == "excalidraw"
    types = [element["type"] for element in doc["elements"]]
    assert types.count("rectangle") == 5
    assert types.count("arrow") == 3


def test_export_excalidraw_device_subgraph(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path)
    out_path = tmp_path / "sub.excalidraw.json"
    result = runner.invoke(
        app,
        [
            "export",
            "excalidraw",
            str(out_path),
            "--device",
            "edge-fw01",
            "--home",
            str(workspace.home),
        ],
    )
    assert result.exit_code == 0
    doc = json.loads(out_path.read_text(encoding="utf-8"))
    rectangles = [e for e in doc["elements"] if e["type"] == "rectangle"]
    assert {r["id"] for r in rectangles} == {
        "node-edge-fw01",
        "node-core-rtr01",
        "node-leaf-sw01",
        "node-leaf-sw02",
    }
