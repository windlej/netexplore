"""Shared parsing helpers for vendor CLI table output.

These are intentionally lenient: real device output varies by version/firmware.
Each helper returns best-effort normalized data. Where a vendor's format is
well-defined the parser is tight; otherwise it degrades gracefully.
"""

from __future__ import annotations

import re

_STATUS_UP = {"up", "connected", "ok", "--up", "up "}
_STATUS_DOWN = {"down", "notconnect", "down ", "admin down", "disconnect"}


def parse_simple_table(
    text: str,
    *,
    skip_prefixes: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    """Parse a whitespace-delimited *or* fixed-width table with a header line.

    The header's column offsets are used to slice each data row positionally.
    This correctly handles values containing spaces (e.g. descriptions).
    Returns one dict per data row, keyed by the (lowercased) header cells.
    """
    lines = text.splitlines()

    # Locate the header line (first non-blank, non-underline line).
    header_idx: int | None = None
    for i, line in enumerate(lines):
        s = line.strip()
        if not s:
            continue
        if set(s) <= {"-", "_", "."}:
            continue
        header_idx = i
        break
    if header_idx is None:
        return []

    header_line = lines[header_idx]
    token_starts: list[int] = [m.start() for m in re.finditer(r"\S+", header_line)]
    if not token_starts:
        return []
    # Column spans: each column extends from its token start to the next column's
    # start (or end-of-line for the last column).
    spans: list[tuple[int, int]] = [
        (token_starts[i], token_starts[i + 1] if i + 1 < len(token_starts) else len(header_line))
        for i in range(len(token_starts))
    ]
    headers = [header_line[s:e].strip().lower() for s, e in spans]

    rows: list[dict[str, str]] = []
    for line in lines[header_idx + 1 :]:
        stripped = line.strip()
        if not stripped:
            continue
        if set(stripped) <= {"-", "_", "."}:
            continue
        if line.startswith(skip_prefixes):
            continue
        row: dict[str, str] = {}
        for (col_start, col_end), head in zip(spans, headers, strict=False):
            actual_end = min(col_end, len(line))
            value = line[col_start:actual_end].strip() if col_start < actual_end else ""
            row[head] = value
        rows.append(row)
    return rows


def is_link_up(value: str | None) -> bool:
    """Heuristic for a status value meaning 'up'."""
    if not value:
        return False
    v = value.strip().lower()
    return v in _STATUS_UP or v.startswith("up")


def is_link_down(value: str | None) -> bool:
    """Heuristic for a status value meaning 'down'."""
    if not value:
        return False
    v = value.strip().lower()
    return v in _STATUS_DOWN or v.startswith("down") or v.startswith("notconnect")


def extract_kv(text: str, *, key: str) -> str | None:
    """Extract ``Key: value`` from text, ignoring case on the key."""
    m = re.search(
        rf"^\s*{re.escape(key)}\s*:\s*(.*)$", text, flags=re.IGNORECASE | re.MULTILINE
    )
    if not m:
        return None
    value = m.group(1).strip()
    return value or None


def split_blocks(text: str, *, separator: str = "-") -> list[str]:
    """Split multi-neighbor output into per-entry blocks.

    Vendor entries are usually separated by a line of dashes (e.g. LLDP '---').
    We keep each block including its separator line so parsers can split further.
    """
    blocks: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        current.append(line)
        if set(line.strip()) == {"-"}:
            blocks.append("\n".join(current))
            current = []
    if current:
        blocks.append("\n".join(current))
    return [b for b in blocks if b.strip()]
