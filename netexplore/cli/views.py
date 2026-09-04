"""Rendering helpers for the CLI diff, history, and VLAN views.

Pure-ish helpers that build colored rich output from git/sqlite data so the
Typer commands in :mod:`netexplore.cli.main` stay thin and testable. The group
run views (``group_runs_table`` / ``group_runs_text``) and the per-device
status views (``device_status_table`` / ``device_status_text``) read the same
``runs/`` JSON metadata that ``netexplore.snapshot.groups`` exposes, keeping
the CLI and TUI on one read path.
"""

from __future__ import annotations

import csv
import difflib
import io
import re
from collections.abc import Sequence
from typing import Any

from rich.table import Table
from rich.text import Text

from netexplore.snapshot import SnapshotRecord
from netexplore.snapshot.groups import DeviceStatus, GroupRun

_WORD_RE = re.compile(r"[\w\-./:]+")
_STATUS_STYLES = {
    "added": "bold green",
    "removed": "bold red",
    "changed": "bold magenta",
    "unchanged": "dim",
}


def unified_diff_lines(
    a_name: str,
    a_text: str,
    b_name: str,
    b_text: str,
    *,
    context: int = 3,
) -> list[Text]:
    """Return a colorized unified diff between two config texts.

    Lines are colored: added (green), removed (red), hunks (cyan), and the
    file headers (bold yellow). Empty output means the texts are identical.
    """
    a_lines = a_text.splitlines(keepends=True)
    b_lines = b_text.splitlines(keepends=True)
    out: list[Text] = []
    for line in difflib.unified_diff(
        a_lines,
        b_lines,
        fromfile=a_name,
        tofile=b_name,
        n=context,
    ):
        stripped = line.rstrip("\n")
        if line.startswith("--- ") or line.startswith("+++ "):
            out.append(Text(stripped, style="bold yellow"))
        elif line.startswith("@@"):
            out.append(Text(stripped, style="cyan"))
        elif line.startswith("+"):
            out.append(Text(stripped, style="green"))
        elif line.startswith("-"):
            out.append(Text(stripped, style="red"))
        else:
            out.append(Text(stripped))
    return out


def word_diff_lines(
    a_name: str,
    a_text: str,
    b_name: str,
    b_text: str,
    *,
    context: int = 3,
) -> list[Text]:
    """Return a unified diff whose changed lines get intra-line emphasis.

    Changed lines are colored whole-line (green added / red removed) and the
    exact words that changed are marked bold-inverse so the eye lands on the
    precise token delta. Empty output means the texts are identical.
    """
    a_lines = a_text.splitlines()
    b_lines = b_text.splitlines()
    matcher = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    hunks = _line_hunks(
        matcher.get_opcodes(), context=context, a_len=len(a_lines), b_len=len(b_lines)
    )
    if not hunks:
        return []
    out: list[Text] = [
        Text(f"--- {a_name}", style="bold yellow"),
        Text(f"+++ {b_name}", style="bold yellow"),
    ]
    for a_low, a_high, b_low, b_high in hunks:
        a_len = a_high - a_low
        b_len = b_high - b_low
        out.append(
            Text(f"@@ -{a_low + 1},{a_len} +{b_low + 1},{b_len} @@", style="cyan")
        )
        for tag, i1, i2, j1, j2 in _hunk_events(
            matcher.get_opcodes(), a_low, a_high, b_low, b_high
        ):
            if tag == "context":
                for line in a_lines[i1:i2]:
                    out.append(Text(line))
            elif tag == "delete":
                for line in a_lines[i1:i2]:
                    out.append(Text(f"-{line}", style="red"))
            elif tag == "insert":
                for line in b_lines[j1:j2]:
                    out.append(Text(f"+{line}", style="green"))
            else:
                paired = min(i2 - i1, j2 - j1)
                for k in range(paired):
                    out.extend(_word_pair_lines(a_lines[i1 + k], b_lines[j1 + k]))
                for line in a_lines[i1 + paired : i2]:
                    out.append(Text(f"-{line}", style="red"))
                for line in b_lines[j1 + paired : j2]:
                    out.append(Text(f"+{line}", style="green"))
    return out


def _line_hunks(
    opcodes: Sequence[tuple[str, int, int, int, int]],
    *,
    context: int,
    a_len: int,
    b_len: int,
) -> list[tuple[int, int, int, int]]:
    """Group change opcodes into hunk spans, padded with ``context`` lines.

    Each hunk is ``(a_low, a_high, b_low, b_high)`` following difflib's
    convention of *half-open* ranges whose contents include the context. The
    ranges are clamped to the actual file lengths.
    """
    changes = [op for op in opcodes if op[0] != "equal"]
    if not changes:
        return []
    hunks: list[tuple[int, int, int, int]] = []
    for _tag, i1, i2, j1, j2 in changes:
        a_low, a_high = max(i1 - context, 0), min(i2 + context, a_len)
        b_low, b_high = max(j1 - context, 0), min(j2 + context, b_len)
        if hunks and a_low <= hunks[-1][1]:
            prev = hunks.pop()
            hunks.append(
                (prev[0], max(prev[1], a_high), prev[2], max(prev[3], b_high))
            )
        else:
            hunks.append((a_low, a_high, b_low, b_high))
    return hunks


def _hunk_events(
    opcodes: Sequence[tuple[str, int, int, int, int]],
    a_low: int,
    a_high: int,
    b_low: int,
    b_high: int,
) -> list[tuple[str, int, int, int, int]]:
    """Slice each opcode to the parts overlapping a hunk span."""
    events: list[tuple[str, int, int, int, int]] = []
    for tag, i1, i2, j1, j2 in opcodes:
        ia1, ia2 = max(i1, a_low), min(i2, a_high)
        jb1, jb2 = max(j1, b_low), min(j2, b_high)
        if tag == "equal":
            if ia1 < ia2:
                events.append(("context", ia1, ia2, jb1, jb2))
        elif ia1 < ia2 or jb1 < jb2:
            events.append((tag, ia1, ia2, jb1, jb2))
    return events


def _word_pair_lines(old_line: str, new_line: str) -> list[Text]:
    """Render a changed line pair with intra-line word emphasis."""
    removed = Text(f"-{old_line}", style="red")
    added = Text(f"+{new_line}", style="green")
    matcher = difflib.SequenceMatcher(None, old_line, new_line, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op in ("delete", "replace"):
            _emphasize_words(removed, old_line, i1, i2, mark="bold red reverse")
        if op in ("insert", "replace"):
            _emphasize_words(added, new_line, j1, j2, mark="bold green reverse")
    return [removed, added]


def _emphasize_words(
    text: Text, content: str, start: int, end: int, *, mark: str
) -> None:
    """Bold-inverse the word tokens within ``content[start:end]`` of ``text``."""
    for token in _WORD_RE.finditer(content[start:end]):
        pos_a = start + token.start() + 1  # skip the leading +/- marker
        pos_b = start + token.end() + 1
        text.stylize(mark, pos_a, pos_b)


def diff_stat_counts(a_text: str, b_text: str) -> tuple[int, int]:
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


def diff_stat_table(rows: Sequence[dict[str, Any]]) -> Table:
    """Build a per-device change-count table for ``diff --all --stat``."""
    table = Table(title="Diff stat")
    table.add_column("Device", style="cyan")
    table.add_column("Status")
    table.add_column("Added", justify="right", style="green")
    table.add_column("Removed", justify="right", style="red")
    for row in rows:
        table.add_row(
            row["device"],
            row["status"],
            str(row["added"]),
            str(row["removed"]),
        )
    return table


def device_diff_lines(
    device: str,
    status: str,
    a_name: str,
    a_text: str,
    b_name: str,
    b_text: str,
    *,
    context: int = 3,
    word_diff: bool = False,
) -> list[Text]:
    """Return the device header plus the diff body for one ``diff --all`` row.

    ``status`` is one of ``changed``/``added``/``removed``/``unchanged``; only
    the first three carry a diff body (the changed device's config).
    """
    out = [Text(f"== {device} [{status}] ==", style=_STATUS_STYLES[status])]
    if status == "unchanged":
        return out
    if word_diff:
        out.extend(word_diff_lines(a_name, a_text, b_name, b_text, context=context))
    else:
        out.extend(unified_diff_lines(a_name, a_text, b_name, b_text, context=context))
    return out


def history_text(
    rows: Sequence[dict[str, Any]],
    fmt: str,
) -> str:
    """Render ``history`` rows in a machine-friendly format.

    Supported formats: ``oneline`` (``<short-hash> <date> <author-email>
    <subject>``) and ``csv`` (header + rows).
    """
    if fmt == "oneline":
        lines = [
            f"{row['commit'][:8]} {row['date']} {row['author_email']} {row['message']}"
            for row in rows
        ]
        return "\n".join(lines)
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["commit", "date", "author", "author_email", "message"])
        for row in rows:
            writer.writerow(
                [row["commit"], row["date"], row["author"], row["author_email"], row["message"]]
            )
        return buf.getvalue().rstrip("\n")
    raise ValueError(f"unsupported history format: {fmt!r}")


def history_table(rows: Sequence[dict[str, Any]]) -> Table:
    """Build a rich table from :meth:`GitStore.log` entries."""
    table = Table(title="Snapshot History")
    table.add_column("Commit", style="cyan")
    table.add_column("Date")
    table.add_column("Author", style="magenta")
    table.add_column("Message")
    for row in rows:
        table.add_row(
            row["commit"][:8],
            row["date"][:16],
            row["author"],
            row["message"],
        )
    return table


def device_table(rows: Sequence[dict[str, Any]]) -> Table:
    """Build a rich device-metadata table from :func:`catalog.device_rows`."""
    table = Table(title="Devices")
    table.add_column("Name", style="cyan")
    table.add_column("Vendor")
    table.add_column("Model")
    table.add_column("OS Version")
    table.add_column("Hostname")
    table.add_column("Site")
    table.add_column("Role")
    table.add_column("Last Seen")
    table.add_column("Git Commit", overflow="fold")
    for row in rows:
        table.add_row(
            row["name"],
            row["vendor"] or "",
            row["model"] or "",
            row["os_version"] or "",
            row["hostname"] or "",
            row["site"] or "",
            row["role"] or "",
            row["last_seen"] or "",
            row["git_commit"] or "",
        )
    return table


def devices_text(rows: Sequence[dict[str, Any]], fmt: str) -> str:
    """Render ``devices`` rows in csv, mirroring ``history --format csv``."""
    if fmt != "csv":
        raise ValueError(f"unsupported devices format: {fmt!r}")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["name", "vendor", "model", "os_version", "hostname", "site", "role", "last_seen", "git_commit"]
    )
    for row in rows:
        writer.writerow(
            [
                row["name"],
                row["vendor"],
                row["model"],
                row["os_version"],
                row["hostname"],
                row["site"],
                row["role"],
                row["last_seen"],
                row["git_commit"],
            ]
        )
    return buf.getvalue().rstrip("\n")


def stats_table(stats: dict[str, Any]) -> Table:
    """Build a per-device snapshot-outcome table from catalog.snapshot_index_stats."""
    table = Table(title="Snapshot Stats")
    table.add_column("Device", style="cyan")
    table.add_column("OK", justify="right", style="green")
    table.add_column("Failed", justify="right", style="red")
    table.add_column("Total", justify="right")
    for row in stats["by_device"]:
        table.add_row(row["device"], str(row["ok"]), str(row["failed"]), str(row["total"]))
    by_outcome = stats["by_outcome"]
    table.add_row(
        "TOTAL",
        str(by_outcome.get("ok", 0)),
        str(by_outcome.get("failed", 0)),
        str(stats["total"]),
        style="bold",
    )
    return table


def vlan_table(rows: Sequence[dict[str, Any]]) -> Table:
    """Build a rich table from :func:`catalog.vlan_rows`."""
    table = Table(title="VLANs")
    table.add_column("VLAN ID", justify="right", style="cyan")
    table.add_column("Name")
    table.add_column("Status")
    table.add_column("Interfaces")
    for row in rows:
        table.add_row(
            str(row["vlan_id"]),
            row["name"] or "",
            row["status"] or "",
            row["interfaces"] or "",
        )
    return table


# ---------------------------------------------------------------------------
# Group runs (M10): render the runs/ JSON metadata layer
# ---------------------------------------------------------------------------


def _device_run_label(device: dict[str, str]) -> str:
    """Compact per-device run summary: ``name outcome @commit`` or ``name failed: err``."""
    commit = f" @{device['git_commit'][:8]}" if device["git_commit"] else ""
    error = f": {device['error']}" if device["error"] else ""
    return f"{device['device']} {device['outcome']}{commit}{error}"


def _device_run_rows(records: Sequence[SnapshotRecord]) -> list[dict[str, str]]:
    """Flatten a run's snapshot records into per-device row dicts."""
    return [
        {
            "device": record.device,
            "outcome": record.outcome,
            "git_commit": record.git_commit or "",
            "error": record.error or "",
        }
        for record in records
    ]


def group_run_rows(runs: Sequence[GroupRun]) -> list[dict[str, Any]]:
    """Flatten group runs into row dicts for the table and csv renderers."""
    rows: list[dict[str, Any]] = []
    for run in runs:
        ok = sum(1 for record in run.records if record.outcome == "ok")
        rows.append(
            {
                "name": run.name,
                "group": run.group,
                "date": run.date,
                "ts": run.ts,
                "branch": run.branch,
                "live": len(run.live_devices),
                "recorded": len(run.records),
                "ok": ok,
                "failed": len(run.records) - ok,
                "devices": _device_run_rows(run.records),
            }
        )
    return rows


def group_runs_table(rows: Sequence[dict[str, Any]]) -> Table:
    """Build a rich table of ``runs/`` metadata, one row per run."""
    table = Table(title="Group Runs")
    table.add_column("Name", style="cyan")
    table.add_column("Group")
    table.add_column("Date")
    table.add_column("Time")
    table.add_column("Branch")
    table.add_column("Live", justify="right")
    table.add_column("Recorded", justify="right")
    table.add_column("OK", justify="right", style="green")
    table.add_column("Failed", justify="right", style="red")
    table.add_column("Devices")
    for row in rows:
        table.add_row(
            row["name"],
            row["group"],
            row["date"],
            (row["ts"] or "")[:16],
            row["branch"],
            str(row["live"]),
            str(row["recorded"]),
            str(row["ok"]),
            str(row["failed"]),
            ", ".join(_device_run_label(device) for device in row["devices"]),
        )
    return table


def group_runs_text(rows: Sequence[dict[str, Any]], fmt: str) -> str:
    """Render ``group-runs list`` rows in csv, mirroring ``history``/``devices``."""
    if fmt != "csv":
        raise ValueError(f"unsupported group-runs format: {fmt!r}")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["name", "group", "date", "ts", "branch", "live", "recorded", "ok", "failed", "devices"])
    for row in rows:
        writer.writerow(
            [
                row["name"],
                row["group"],
                row["date"],
                row["ts"],
                row["branch"],
                row["live"],
                row["recorded"],
                row["ok"],
                row["failed"],
                "; ".join(_device_run_label(device) for device in row["devices"]),
            ]
        )
    return buf.getvalue().rstrip("\n")


def group_run_summary_lines(runs: Sequence[GroupRun]) -> list[str]:
    """Per-group totals plus a grand total over the listed runs.

    Device and live-device sets are unioned across each group's runs so a
    device counted once in a multi-run group is not double-counted; run and
    snapshot counts are summed.
    """
    grouped: dict[str, dict[str, Any]] = {}
    for run in runs:
        entry = grouped.setdefault(
            run.group, {"devices": set(), "live": set(), "runs": 0, "recorded": 0}
        )
        entry["devices"].update(run.devices)
        entry["live"].update(run.live_devices)
        entry["runs"] += 1
        entry["recorded"] += len(run.records)

    lines: list[str] = []
    for group in sorted(grouped):
        entry = grouped[group]
        lines.append(
            f"{group}: {entry['runs']} run(s), {len(entry['live'])}/{len(entry['devices'])} "
            f"device(s) live, {entry['recorded']} snapshot(s) catalogued"
        )
    total_run_groups = len(grouped)
    total_runs = sum(entry["runs"] for entry in grouped.values())
    total_devices = {device for entry in grouped.values() for device in entry["devices"]}
    total_live = {device for entry in grouped.values() for device in entry["live"]}
    total_recorded = sum(entry["recorded"] for entry in grouped.values())
    lines.append(
        f"TOTAL: {total_run_groups} group(s), {total_runs} run(s), "
        f"{len(total_live)}/{len(total_devices)} device(s) live, "
        f"{total_recorded} snapshot(s) catalogued"
    )
    return lines


# ---------------------------------------------------------------------------
# Device status (M11): consolidated per-device view over the runs/ layer
# ---------------------------------------------------------------------------

_PENDING_NOTE = "not seen in any run"


def device_status_rows(statuses: Sequence[DeviceStatus]) -> list[dict[str, Any]]:
    """Flatten device status rows for the table and csv renderers."""
    return [
        {
            "device": status.device,
            "groups": ", ".join(status.groups),
            "live": "yes" if status.live else "no",
            "last_run": status.last_run or "",
            "outcome": status.outcome,
            "git_commit": status.git_commit or "",
            "error": _PENDING_NOTE if status.outcome == "pending" else (status.error or ""),
        }
        for status in statuses
    ]


def device_status_table(rows: Sequence[dict[str, Any]]) -> Table:
    """Build a rich per-device status table, one row per group-branch device."""
    table = Table(title="Device Status")
    table.add_column("Device", style="cyan")
    table.add_column("Groups")
    table.add_column("Live")
    table.add_column("Last Run")
    table.add_column("Outcome")
    table.add_column("Commit")
    table.add_column("Error")
    for row in rows:
        outcome = str(row["outcome"])
        style = (
            "green"
            if outcome == "ok"
            else ("red" if outcome == "failed" else ("bold yellow" if outcome == "pending" else None))
        )
        table.add_row(
            row["device"],
            row["groups"],
            row["live"],
            row["last_run"],
            outcome,
            (str(row["git_commit"]) or "")[:8],
            row["error"],
            style=style,
        )
    return table


def device_status_text(rows: Sequence[dict[str, Any]], fmt: str) -> str:
    """Render ``snapshot-group status`` rows in csv, mirroring the other views."""
    if fmt != "csv":
        raise ValueError(f"unsupported device-status format: {fmt!r}")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["device", "groups", "live", "last_run", "outcome", "git_commit", "error"])
    for row in rows:
        writer.writerow(
            [
                row["device"],
                row["groups"],
                row["live"],
                row["last_run"],
                row["outcome"],
                row["git_commit"],
                row["error"],
            ]
        )
    return buf.getvalue().rstrip("\n")


def device_status_summary_lines(statuses: Sequence[DeviceStatus]) -> list[str]:
    """Pending/live/total lines over a device status report."""
    pending = [status.device for status in statuses if status.outcome == "pending"]
    lines: list[str] = []
    if pending:
        lines.append(f"PENDING: {len(pending)} device(s): {', '.join(pending)}")
    seen = [status for status in statuses if status.outcome != "pending"]
    if seen:
        youngest = max(seen, key=lambda status: status.last_run or "")
        lines.append(f"LAST SEEN: newest run across devices is {youngest.last_run}")
    else:
        lines.append("LAST SEEN: no device has a recorded run yet")
    live_count = sum(1 for status in statuses if status.live)
    ok_count = sum(1 for status in statuses if status.outcome == "ok")
    failed_count = sum(1 for status in statuses if status.outcome == "failed")
    lines.append(
        f"TOTAL: {len(statuses)} device(s), {live_count} live, "
        f"{ok_count} ok, {failed_count} failed, {len(pending)} pending"
    )
    return lines
