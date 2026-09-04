"""Inventory YAML loading, validation, and convenience lookups."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from netexplore.inventory.models import Device, Inventory


class InventoryError(RuntimeError):
    """Raised when the inventory file is missing or invalid."""


def load_inventory(path: str | Path) -> Inventory:
    """Load and validate an inventory YAML file."""
    p = Path(path)
    if not p.exists():
        raise InventoryError(f"inventory file not found: {p}")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise InventoryError(f"invalid YAML in {p}: {exc}") from exc

    if raw is None:
        raise InventoryError(f"inventory file is empty: {p}")
    try:
        return Inventory.model_validate(raw)
    except ValidationError as exc:
        raise InventoryError(f"invalid inventory schema in {p}:\n{exc}") from exc


def device_map(inventory: Inventory) -> dict[str, Device]:
    """Return {name: Device} for quick lookups; later entries win."""
    return {dev.name: dev for dev in inventory.devices}
