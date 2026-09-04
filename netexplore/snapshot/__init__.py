"""Snapshot engine: collect, sanitize, store, and record device configs.

For each device the engine:
  1. resolves credentials (env vars / keyring) via M1,
  2. opens a netmiko connection using the platform driver's ``netmiko_types``,
  3. runs :meth:`PlatformDriver.collect` to pull the raw config (and facts,
     vlans, neighbors, interfaces),
  4. scrubs secrets from the config with the :mod:`sanitizer`,
  5. writes the sanitized config into the git snapshot repo and commits once
     per batch,
  6. appends a :class:`SnapshotRecord` row to the SQLite snapshot index.

The whole loop is non-interactive and cron-safe.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import netmiko

from netexplore.config.settings import Workspace
from netexplore.inventory.credentials import ResolvedCredential, resolve
from netexplore.inventory.loader import load_inventory
from netexplore.inventory.models import Device, Inventory
from netexplore.platforms import get_platform, load_builtin_platforms
from netexplore.platforms.base import PlatformDriver
from netexplore.snapshot import snapshots_db
from netexplore.snapshot.git_store import GitStore, GitStoreError
from netexplore.snapshot.sanitizer import Sanitizer

__all__ = [
    "GitStore",
    "GitStoreError",
    "Sanitizer",
    "SnapshotEngine",
    "SnapshotError",
    "SnapshotRecord",
]


class SnapshotError(RuntimeError):
    """Base for snapshot-engine failures."""


@dataclass
class SnapshotRecord:
    """The persisted outcome of one device snapshot run."""

    snapshot_id: str
    ts: str
    device: str
    git_commit: str | None
    outcome: str
    error: str | None = None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SnapshotEngine:
    """Runs the snapshot loop for a workspace's inventory."""

    def __init__(self, workspace: Workspace, *, sanitizer: Sanitizer | None = None) -> None:
        self.workspace = workspace
        self._sanitizer = sanitizer or Sanitizer()

    def snapshot_devices(self, device_names: list[str]) -> list[SnapshotRecord]:
        """Snapshot the given devices (by inventory name)."""
        inventory = load_inventory(self.workspace.inventory_path)
        devices = [inventory.device(name) for name in device_names]
        return self._run(inventory, devices)

    def snapshot_all(self) -> list[SnapshotRecord]:
        """Snapshot every device in the inventory."""
        inventory = load_inventory(self.workspace.inventory_path)
        return self._run(inventory, inventory.devices)

    # -- internals ---------------------------------------------------------------
    def _run(self, inventory: Inventory, devices: list[Device]) -> list[SnapshotRecord]:
        load_builtin_platforms()
        self.workspace.ensure_dirs()
        store = GitStore(self.workspace.repo_path)
        store.init_if_needed()
        conn = snapshots_db.open_db(self.workspace.db_path)

        pending: list[tuple[SnapshotRecord, bool]] = []
        try:
            for device in devices:
                pending.append(self._collect_one(store, inventory, device))

            changed = any(changed for _, changed in pending)
            commit = store.commit(self._commit_message(devices)) if changed else store.head()

            records: list[SnapshotRecord] = []
            for record, _changed in pending:
                if record.outcome == "ok":
                    record.git_commit = commit
                records.append(self._persist(conn, record))
            return records
        finally:
            conn.close()

    def _collect_one(
        self, store: GitStore, inventory: Inventory, device: Device
    ) -> tuple[SnapshotRecord, bool]:
        try:
            config = self._collect_sanitized(inventory, device)
            if not config.strip():
                raise SnapshotError("collection returned an empty config")
            changed = store.write(device.name, config)
        except Exception as exc:
            return (
                SnapshotRecord(
                    snapshot_id=uuid.uuid4().hex,
                    ts=_now_iso(),
                    device=device.name,
                    git_commit=None,
                    outcome="failed",
                    error=str(exc),
                ),
                False,
            )
        return (
            SnapshotRecord(
                snapshot_id=uuid.uuid4().hex,
                ts=_now_iso(),
                device=device.name,
                git_commit=None,
                outcome="ok",
            ),
            changed,
        )

    def _collect_sanitized(self, inventory: Inventory, device: Device) -> str:
        driver_cls = get_platform(device.platform)
        if driver_cls is None:
            raise SnapshotError(f"unknown platform {device.platform!r}")
        driver = driver_cls()
        profile = inventory.credential(device.creds)
        credential = resolve(profile)
        port = device.effective_port(profile)
        conn = self._connect(driver, device, credential, port)
        try:
            state = driver.collect(conn)
        finally:
            conn.disconnect()
        return self._sanitizer.scrub(state.config_raw)

    def _connect(
        self,
        driver: PlatformDriver,
        device: Device,
        credential: ResolvedCredential,
        port: int,
    ) -> Any:
        """Open a netmiko connection with the driver's device_type."""
        device_type = driver.netmiko_types[0] if driver.netmiko_types else device.platform
        kwargs = credential.as_netmiko_kwargs(port=port)
        kwargs["device_type"] = device_type
        kwargs["host"] = device.host
        kwargs["timeout"] = device.timeout
        return netmiko.ConnectHandler(**kwargs)

    def _persist(self, conn: Any, record: SnapshotRecord) -> SnapshotRecord:
        row = snapshots_db.record_snapshot(
            conn,
            snapshot_id=record.snapshot_id,
            ts=record.ts,
            device=record.device,
            git_commit=record.git_commit,
            outcome=record.outcome,
            error=record.error,
        )
        return SnapshotRecord(**row)

    @staticmethod
    def _commit_message(devices: list[Device]) -> str:
        names = ", ".join(d.name for d in devices)
        return f"snapshot: {len(devices)} device(s): {names}"
