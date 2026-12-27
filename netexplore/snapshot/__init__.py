"""Snapshot engine: collect, sanitize, store, and record device configs.

For each device the engine:
  1. resolves credentials (env vars / keyring) via M1,
  2. opens a netmiko connection using the platform driver's ``netmiko_types``,
  3. runs :meth:`PlatformDriver.collect` to pull the raw config (and facts,
     vlans, neighbors, interfaces),
  4. scrubs secrets from the config and the facts with the :mod:`sanitizer`,
  5. writes the sanitized config into the git snapshot repo and commits once
     per batch,
  6. appends a :class:`SnapshotRecord` row to the SQLite snapshot index.

The whole loop is non-interactive and cron-safe.
"""

from __future__ import annotations

import json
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
from netexplore.platforms.types import CollectedState
from netexplore.snapshot import snapshots_db
from netexplore.snapshot.git_store import GitStore, GitStoreError
from netexplore.snapshot.sanitizer import Sanitizer
from netexplore.store import catalog

__all__ = [
    "GitStore",
    "GitStoreError",
    "Sanitizer",
    "SnapshotEngine",
    "SnapshotError",
    "SnapshotRecord",
    "GROUP_BRANCH_PREFIX",
    "GroupRun",
    "GroupSnapshotter",
    "group_from_branch",
    "list_runs",
    "read_run",
    "DeviceStatus",
    "report_devices",
    "build_device_report",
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


@dataclass
class _Collected:
    """Internal per-device snapshot result bundle."""

    device: Device
    record: SnapshotRecord
    state: CollectedState | None
    changed: bool


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SnapshotEngine:
    """Runs the snapshot loop for a workspace's inventory."""

    def __init__(self, workspace: Workspace, *, sanitizer: Sanitizer | None = None) -> None:
        self.workspace = workspace
        self._sanitizer = sanitizer or Sanitizer()

    def snapshot_devices(
        self, device_names: list[str], *, run_name: str | None = None
    ) -> list[SnapshotRecord]:
        """Snapshot the given devices (by inventory name).

        ``run_name`` optionally names the batch (used by ``snapshot-group`` to
        tag commits ``<group>-<YYYYMMDD>-<index>``); it defaults to a plain
        device-count summary.
        """
        inventory = load_inventory(self.workspace.inventory_path)
        devices = [inventory.device(name) for name in device_names]
        return self._run(inventory, devices, run_name=run_name)

    def snapshot_all(self) -> list[SnapshotRecord]:
        """Snapshot every device in the inventory."""
        inventory = load_inventory(self.workspace.inventory_path)
        return self._run(inventory, inventory.devices)

    # -- internals ---------------------------------------------------------------
    def _run(
        self,
        inventory: Inventory,
        devices: list[Device],
        *,
        run_name: str | None = None,
    ) -> list[SnapshotRecord]:
        load_builtin_platforms()
        self.workspace.ensure_dirs()
        store = GitStore(self.workspace.repo_path)
        store.init_if_needed()
        conn = snapshots_db.open_db(self.workspace.db_path)
        catalog.ensure_schema(conn)

        pending: list[_Collected] = []
        try:
            for device in devices:
                pending.append(self._collect_one(store, inventory, device))

            changed = any(collected.changed for collected in pending)
            commit = (
                store.commit(self._commit_message(devices, run_name=run_name))
                if changed
                else store.head()
            )
            ts = _now_iso()

            records: list[SnapshotRecord] = []
            for collected in pending:
                record = collected.record
                if record.outcome == "ok":
                    record.git_commit = commit
                records.append(self._persist(conn, record))
                self._catalog(conn, collected, commit=commit, ts=ts)
            return records
        finally:
            conn.close()

    def _catalog(
        self, conn: Any, collected: _Collected, *, commit: str | None, ts: str
    ) -> None:
        """Populate the SQLite catalog from a collection result."""
        record = collected.record
        catalog.record_index(
            conn,
            snapshot_id=record.snapshot_id,
            device=record.device,
            ts=record.ts,
            git_commit=record.git_commit,
            outcome=record.outcome,
            error=record.error,
        )
        if record.outcome != "ok" or collected.state is None:
            return
        catalog.upsert_device(
            conn,
            collected.device,
            collected.state.facts,
            git_commit=commit,
            ts=ts,
        )
        catalog.upsert_vlans(
            conn,
            collected.device,
            collected.state.vlans,
            git_commit=commit,
            ts=ts,
        )

    def _collect_one(
        self, store: GitStore, inventory: Inventory, device: Device
    ) -> _Collected:
        failed = SnapshotRecord(
            snapshot_id=uuid.uuid4().hex,
            ts=_now_iso(),
            device=device.name,
            git_commit=None,
            outcome="failed",
            error="",
        )
        try:
            config, state = self._collect_sanitized(inventory, device)
            if not config.strip():
                raise SnapshotError("collection returned an empty config")
            changed = store.write(device.name, config)
            changed = store.write_facts(
                device.name, json.dumps(self._scrub_strings(state.to_dict()), indent=2)
            ) or changed
            record = SnapshotRecord(
                snapshot_id=uuid.uuid4().hex,
                ts=_now_iso(),
                device=device.name,
                git_commit=None,
                outcome="ok",
            )
            return _Collected(device=device, record=record, state=state, changed=changed)
        except Exception as exc:
            failed.error = str(exc)
            return _Collected(device=device, record=failed, state=None, changed=False)

    def _collect_sanitized(self, inventory: Inventory, device: Device) -> tuple[str, CollectedState]:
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
        return self._sanitizer.scrub(state.config_raw), state

    def _scrub_strings(self, value: Any) -> Any:
        """Scrub every string in JSON-like data: descriptions can hold secrets too."""
        if isinstance(value, str):
            return self._sanitizer.scrub(value)
        if isinstance(value, dict):
            return {key: self._scrub_strings(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._scrub_strings(item) for item in value]
        return value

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
    def _commit_message(devices: list[Device], *, run_name: str | None = None) -> str:
        names = ", ".join(d.name for d in devices)
        prefix = f"snapshot-group {run_name}" if run_name else "snapshot"
        return f"{prefix}: {len(devices)} device(s): {names}"


# Group snapshot runs (M9) are re-exported here, after SnapshotEngine is
# defined, so the group module can reuse the engine without a circular import.
from netexplore.snapshot.groups import (  # noqa: E402
    GROUP_BRANCH_PREFIX,
    DeviceStatus,
    GroupRun,
    GroupSnapshotter,
    build_device_report,
    group_from_branch,
    list_runs,
    read_run,
    report_devices,
)
