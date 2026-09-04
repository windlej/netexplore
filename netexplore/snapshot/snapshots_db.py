"""Append-only snapshot index persisted in the workspace SQLite database.

A snapshot row records *that* a collection ran and how it ended (ok/failed),
which git commit it is associated with, and when it happened. The index is
purely historical; the git store remains the source of truth for configs.

SQLite is used via the standard library (``sqlite3``) so no new dependency is
required, matching the ``Workspace.db_path`` design.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """\
CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT NOT NULL PRIMARY KEY,
    device TEXT NOT NULL,
    ts TEXT NOT NULL,
    git_commit TEXT,
    outcome TEXT NOT NULL,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_snapshots_device_ts ON snapshots (device, ts);
"""


class SnapshotDbError(RuntimeError):
    """Raised when the snapshot index cannot be opened or written."""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def open_db(db_path: str | Path) -> sqlite3.Connection:
    """Open (creating if needed) the snapshot index database."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def record_snapshot(
    conn: sqlite3.Connection,
    *,
    device: str,
    outcome: str,
    git_commit: str | None = None,
    error: str | None = None,
    ts: str | None = None,
    snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Insert one snapshot row and return its record as a mapping."""
    if outcome not in ("ok", "failed"):
        raise SnapshotDbError(f"invalid outcome {outcome!r}; expected 'ok' or 'failed'")
    snapshot_id = snapshot_id or uuid.uuid4().hex
    row = {
        "snapshot_id": snapshot_id,
        "device": device,
        "ts": ts or _now_iso(),
        "git_commit": git_commit,
        "outcome": outcome,
        "error": error,
    }
    try:
        conn.execute(
            "INSERT INTO snapshots (id, device, ts, git_commit, outcome, error) "
            "VALUES (:snapshot_id, :device, :ts, :git_commit, :outcome, :error)",
            row,
        )
        conn.commit()
    except sqlite3.Error as exc:
        raise SnapshotDbError(f"failed to record snapshot: {exc}") from exc
    return row
