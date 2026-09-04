"""Rendering helpers for the CLI diff, history, and VLAN views.

Pure-ish helpers that build colored rich output from git/sqlite data so the
Typer commands in :mod:`netexplore.cli.main` stay thin and testable.
"""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from typing import Any

from rich.table import Table
from rich.text import Text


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
