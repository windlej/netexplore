"""Tests for inventory loading and the pydantic models."""

from __future__ import annotations

from pathlib import Path

import pytest

from netexplore.inventory.loader import InventoryError, load_inventory
from netexplore.inventory.models import Inventory

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "inventory.example.yaml"

MINIMAL = """
credentials:
  - name: c1
    username: admin
    password_env: ADMIN_PW
devices:
  - name: sw1
    host: 10.1.1.1
    platform: cisco_ios
    creds: c1
"""


def test_load_example_inventory() -> None:
    inv = load_inventory(EXAMPLE)
    assert len(inv.devices) == 6
    assert len(inv.credentials) == 2
    assert len(inv.sites) == 2


def test_minimal_inventory(tmp_path: Path) -> None:
    p = tmp_path / "inventory.yaml"
    p.write_text(MINIMAL, encoding="utf-8")
    inv = load_inventory(p)
    dev = inv.device("sw1")
    assert dev.effective_port(inv.credential("c1")) == 22


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(InventoryError, match="not found"):
        load_inventory(tmp_path / "nope.yaml")


def test_invalid_yaml(tmp_path: Path) -> None:
    p = tmp_path / "inventory.yaml"
    p.write_text("devices: [this is not valid yaml :((", encoding="utf-8")
    with pytest.raises(InventoryError, match="invalid YAML"):
        load_inventory(p)


def test_invalid_schema(tmp_path: Path) -> None:
    p = tmp_path / "inventory.yaml"
    p.write_text("devices:\n  - name: sw1\n    badfield: x\n", encoding="utf-8")
    with pytest.raises(InventoryError, match="invalid inventory schema"):
        load_inventory(p)


def test_empty_file(tmp_path: Path) -> None:
    p = tmp_path / "inventory.yaml"
    p.write_text("", encoding="utf-8")
    with pytest.raises(InventoryError, match="empty"):
        load_inventory(p)


def test_port_override() -> None:
    inv = Inventory.model_validate(
        {
            "credentials": [
                {"name": "c1", "username": "u", "password_env": "P1", "port": 2200}
            ],
            "devices": [
                {
                    "name": "sw1",
                    "host": "10.0.0.1",
                    "platform": "cisco_ios",
                    "creds": "c1",
                    "port": 2222,
                },
                {
                    "name": "sw2",
                    "host": "10.0.0.2",
                    "platform": "cisco_ios",
                    "creds": "c1",
                },
            ],
        }
    )
    c1 = inv.credential("c1")
    assert inv.device("sw1").effective_port(c1) == 2222
    assert inv.device("sw2").effective_port(c1) == 2200


def test_filter_by_site_and_role() -> None:
    inv = Inventory.model_validate(
        {
            "credentials": [{"name": "c1", "username": "u", "password_env": "P1"}],
            "devices": [
                {
                    "name": "a",
                    "host": "h",
                    "platform": "cisco_ios",
                    "creds": "c1",
                    "site": "s1",
                    "role": "core",
                },
                {
                    "name": "b",
                    "host": "h",
                    "platform": "cisco_ios",
                    "creds": "c1",
                    "site": "s1",
                    "role": "dist",
                },
                {"name": "c", "host": "h", "platform": "cisco_ios", "creds": "c1"},
            ],
        }
    )
    assert [d.name for d in inv.devices_for_site("s1", None)] == ["a", "b"]
    assert [d.name for d in inv.devices_for_site("s1", "core")] == ["a"]
    assert [d.name for d in inv.devices_for_site(None, None)] == ["a", "b", "c"]


def test_unknown_lookup_raises() -> None:
    inv = Inventory.model_validate(
        {"credentials": [], "devices": [], "sites": {}}
    )
    with pytest.raises(KeyError):
        inv.device("nope")
    with pytest.raises(KeyError):
        inv.credential("nope")


def test_duplicate_device_names_last_wins() -> None:
    # build a fresh one with a duplicate name
    dup = Inventory.model_validate(
        {
            "credentials": [{"name": "c1", "username": "u", "password_env": "P1"}],
            "devices": [
                {"name": "sw1", "host": "1", "platform": "x", "creds": "c1"},
                {"name": "sw1", "host": "2", "platform": "x", "creds": "c1"},
            ],
        }
    )
    # loader's device_map keeps last-wins
    from netexplore.inventory.loader import device_map

    assert device_map(dup)["sw1"].host == "2"
