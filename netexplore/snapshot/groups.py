"""Group snapshot runs: devices defined by a git branch's facts sidecars.

A *group* is a named set of network devices whose membership is recorded on a
git branch ``netexplore/group-<group>`` inside the snapshot store. Any device
that carries a ``.facts.json`` sidecar on that branch (under ``configs/`` or
the ``head_facts/`` directory) is a member, so a group can name devices that
are no longer present in the live inventory.

``snapshot-group`` fans out to the M3/M4 snapshot engine once per group (each
group snapshots only its own *live subset* of the inventory), names every run
``<group>-<YYYYMMDD>-<index>`` with a per-day ``00``/``01``/``02`` sequence,
and stores a per-run JSON record in the workspace's ``runs/`` directory. That
sits alongside the snapshot-run metadata the engine already persists in the
app-dir SQLite database (M4 decision), so the change stays strictly additive.

The group branch only *defines* membership; the engine commits snapshots to the
current branch and never mutates the group branch.

``read_run`` / ``list_runs`` are the single read path for that ``runs/`` JSON
layer: the CLI ``snapshot-group list`` and ``snapshot-group status`` views and
the TUI "Group Runs" screen all consume these helpers instead of parsing the
metadata themselves. M11 layers :func:`report_devices` on top for a consolidated
per-device health report (the "pre-flight" view): every device named by any
group branch gets a row with its latest outcome/commit/error, or ``pending``.
"""

from __future__ import annotations

import difflib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from netexplore.config.settings import Workspace
from netexplore.inventory.loader import InventoryError, load_inventory
from netexplore.snapshot import SnapshotEngine, SnapshotRecord
from netexplore.snapshot.git_store import GitStore, GitStoreError

GROUP_BRANCH_PREFIX = "netexplore/group-"


def group_from_branch(branch: str) -> str | None:
    """Return the group name for a branch ref, or None if it isn't a group."""
    if not branch.startswith(GROUP_BRANCH_PREFIX):
        return None
    name = branch[len(GROUP_BRANCH_PREFIX) :]
    return name or None


def read_run(path: Path) -> GroupRun | None:
    """Load a single group-run record from a ``runs/`` JSON file.

    Returns None when the file is unreadable, not JSON, or missing the
    ``name``/``group`` keys, so a corrupted metadata record never breaks the
    listing views.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or "name" not in payload or "group" not in payload:
        return None
    return GroupRun.from_dict(payload)


def list_runs(runs_dir: Path, group: str | None = None) -> list[GroupRun]:
    """Return group runs stored under ``runs/``, newest first.

    ``group`` optionally filters to a single group's runs. Records that fail
    :func:`read_run` are skipped rather than raised.
    """
    runs: list[GroupRun] = [
        run
        for path in runs_dir.glob("*.json")
        if (run := read_run(path)) is not None and (group is None or run.group == group)
    ]
    runs.sort(key=lambda run: run.name, reverse=True)
    return runs


@dataclass
class DeviceStatus:
    """One device's consolidated state across its group branch(es) and runs.

    ``outcome`` is the latest recorded snapshot outcome (``ok`` / ``failed``)
    or ``pending`` when the device has never appeared in a run record. ``live``
    marks inventory membership, and ``last_run`` names the run the latest
    outcome came from (None while pending).
    """

    device: str
    groups: tuple[str, ...]
    live: bool
    last_run: str | None
    outcome: str
    git_commit: str | None
    error: str | None


def report_devices(
    runs: Sequence[GroupRun],
    *,
    group_devices: Mapping[str, Sequence[str]],
    live_devices: set[str],
) -> list[DeviceStatus]:
    """Resolve a consolidated per-device status from the ``runs/`` layer.

    Every device named by *any* group branch yields exactly one row (a device
    shared by several groups lists them all). The latest outcome/commit/error
    come from the most recent run record -- ``list_runs`` already returns runs
    newest-first and run names sort lexically == chronologically, so a later
    entry in the sequence wins. Devices with no record at all are ``pending``.
    Deterministic ordering: device name, then group.
    """
    latest: dict[str, tuple[str, str, str | None, str | None]] = {}
    for run in runs:
        for record in run.records:
            previous = latest.get(record.device)
            if previous is not None and previous[0] >= run.name:
                continue
            latest[record.device] = (run.name, record.outcome, record.git_commit, record.error)

    device_groups: dict[str, set[str]] = {}
    for group, devices in group_devices.items():
        for device in devices:
            device_groups.setdefault(device, set()).add(group)

    statuses: list[DeviceStatus] = []
    for device in sorted(device_groups):
        groups = tuple(sorted(device_groups[device]))
        hit = latest.get(device)
        if hit is None:
            statuses.append(
                DeviceStatus(
                    device=device,
                    groups=groups,
                    live=device in live_devices,
                    last_run=None,
                    outcome="pending",
                    git_commit=None,
                    error=None,
                )
            )
            continue
        run_name, outcome, git_commit, error = hit
        statuses.append(
            DeviceStatus(
                device=device,
                groups=groups,
                live=device in live_devices,
                last_run=run_name,
                outcome=outcome,
                git_commit=git_commit,
                error=error,
            )
        )
    return statuses


def build_device_report(workspace: Workspace, *, group: str | None = None) -> list[DeviceStatus]:
    """Wire branches + inventory + runs into :func:`report_devices` for a workspace.

    ``group`` restricts the report to one group's branches and run records.
    A missing/unreadable inventory degrades to "no live devices" rather than
    failing, so the pre-flight status still renders from the group branches.
    """
    snapshotter = GroupSnapshotter(workspace)
    branches = snapshotter.group_branches()
    if group is not None:
        branches = {name: branch for name, branch in branches.items() if name == group}
    group_devices = {
        name: snapshotter.group_devices(branch) for name, branch in branches.items()
    }
    try:
        live_devices = {device.name for device in load_inventory(workspace.inventory_path).devices}
    except InventoryError:
        live_devices = set()
    runs = list_runs(workspace.runs_dir, group=group)
    return report_devices(runs, group_devices=group_devices, live_devices=live_devices)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _diff_stat_counts(a_text: str, b_text: str) -> tuple[int, int]:
    """Return ``(added, removed)`` non-context line counts between two texts."""
    matcher = difflib.SequenceMatcher(
        None, a_text.splitlines(), b_text.splitlines(), autojunk=False
    )
    removed = 0
    added = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            removed += i2 - i1
        if tag in ("insert", "replace"):
            added += j2 - j1
    return added, removed


@dataclass
class GroupRun:
    """The persisted record of one group snapshot run."""

    name: str
    group: str
    date: str
    index: int
    ts: str
    branch: str
    devices: list[str]
    live_devices: list[str]
    records: list[SnapshotRecord]
    uncommitted: list[tuple[str, int, int]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the run for the ``runs/`` JSON metadata record."""
        return {
            "name": self.name,
            "group": self.group,
            "date": self.date,
            "index": self.index,
            "ts": self.ts,
            "branch": self.branch,
            "devices": self.devices,
            "live_devices": self.live_devices,
            "uncommitted": [
                {"device": device, "added": added, "removed": removed}
                for device, added, removed in self.uncommitted
            ],
            "records": [
                {
                    "device": record.device,
                    "outcome": record.outcome,
                    "git_commit": record.git_commit,
                    "snapshot_id": record.snapshot_id,
                    "error": record.error,
                }
                for record in self.records
            ],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> GroupRun:
        """Deserialize a ``runs/`` JSON record back into a GroupRun."""
        records = [
            SnapshotRecord(
                snapshot_id=str(record.get("snapshot_id") or ""),
                ts=str(record.get("ts") or ""),
                device=str(record["device"]),
                git_commit=record.get("git_commit"),
                outcome=str(record["outcome"]),
                error=record.get("error"),
            )
            for record in payload.get("records", [])
        ]
        return cls(
            name=str(payload["name"]),
            group=str(payload["group"]),
            date=str(payload["date"]),
            index=int(payload.get("index", 0)),
            ts=str(payload["ts"]),
            branch=str(payload["branch"]),
            devices=[str(device) for device in payload.get("devices", [])],
            live_devices=[str(device) for device in payload.get("live_devices", [])],
            records=records,
            uncommitted=[
                (str(row["device"]), int(row["added"]), int(row["removed"]))
                for row in payload.get("uncommitted", [])
            ],
        )


class GroupSnapshotter:
    """Resolve group branches from the store and fan out snapshot runs."""

    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self.store = GitStore(workspace.repo_path)

    def group_branches(self) -> dict[str, str]:
        """Map every ``netexplore/group-<group>`` branch to its group name."""
        return {
            group: branch
            for branch in self.store.branches()
            if (group := group_from_branch(branch)) is not None
        }

    def group_devices(self, branch: str) -> list[str]:
        """Every device with a facts sidecar at ``branch`` (configs + head_facts)."""
        return sorted(self.store.facts_files(branch))

    def snapshot(self, group: str, branch: str) -> GroupRun:
        """Run a named snapshot for one group's live subset and persist metadata."""
        workspace = self.workspace
        workspace.ensure_dirs()
        self.store.init_if_needed()
        if branch not in self.store.branches():
            raise GitStoreError(f"no group branch {branch!r} in the snapshot store")

        devices = self.group_devices(branch)
        if not devices:
            raise GitStoreError(f"no facts found on branch {branch!r}")
        uncommitted = self._uncommitted(branch, devices)

        inventory = load_inventory(workspace.inventory_path)
        live_devices = sorted(
            {device.name for device in inventory.devices} & set(devices)
        )

        date = datetime.now(UTC).strftime("%Y%m%d")
        index = self._next_index(group, date)
        name = f"{group}-{date}-{index:02d}"

        records = SnapshotEngine(workspace).snapshot_devices(
            live_devices, run_name=name
        )
        run = GroupRun(
            name=name,
            group=group,
            date=date,
            index=index,
            ts=_now_iso(),
            branch=branch,
            devices=devices,
            live_devices=live_devices,
            records=records,
            uncommitted=uncommitted,
        )
        self._write_metadata(run)
        return run

    # -- internals ---------------------------------------------------------------
    def _uncommitted(
        self, branch: str, devices: Sequence[str]
    ) -> list[tuple[str, int, int]]:
        """Report working-tree configs that differ from the group branch.

        Each row is ``(device, added, removed)`` via the same difflib counts
        the ``diff --stat`` view uses, so the CLI can render "uncommitted
        changes" consistently with the rest of the diff surface.
        """
        rows: list[tuple[str, int, int]] = []
        for device in devices:
            stored = self.store.show(device, branch)
            path = self.store.config_path(device)
            current = path.read_text(encoding="utf-8") if path.exists() else ""
            if stored == current:
                continue
            added, removed = _diff_stat_counts(stored, current)
            rows.append((device, added, removed))
        return rows

    def _next_index(self, group: str, date: str) -> int:
        """Next per-day run index: the count of existing ``<group>-<date>-NN`` files."""
        prefix = f"{group}-{date}-"
        return len(
            [
                path
                for path in self.workspace.runs_dir.glob(f"{group}-{date}-*.json")
                if path.name.startswith(prefix)
                and path.name[len(prefix) : -len(".json")].isdigit()
            ]
        )

    def _write_metadata(self, run: GroupRun) -> Path:
        path = self.workspace.runs_dir / f"{run.name}.json"
        path.write_text(f"{json.dumps(run.to_dict(), indent=2)}\n", encoding="utf-8")
        return path
