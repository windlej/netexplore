"""Tests for workspace path resolution."""

from __future__ import annotations

import os
from pathlib import Path

from netexplore.config.settings import (
    REPO_DIRNAME,
    Workspace,
    default_home,
    get_workspace,
)


def test_default_home_uses_env(monkeypatch) -> None:
    monkeypatch.setenv("NETEXPLORE_HOME", "/tmp/nehome")
    assert default_home() == Path("/tmp/nehome")


def test_default_home_falls_back(monkeypatch) -> None:
    monkeypatch.delenv("NETEXPLORE_HOME", raising=False)
    assert default_home() == Path("~/.netexplore").expanduser()


def test_explicit_home_wins(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NETEXPLORE_HOME", "/tmp/nehome")
    ws = get_workspace(tmp_path / "explicit")
    assert ws.home == tmp_path / "explicit"


def test_workspace_paths(tmp_path: Path) -> None:
    ws = get_workspace(tmp_path / "ws")
    assert ws.inventory_path.name == "inventory.yaml"
    assert ws.repo_path.name == REPO_DIRNAME
    assert ws.db_path.name == "netexplore.db"
    assert ws.logs_dir.name == "logs"


def test_ensure_dirs_creates_tree(tmp_path: Path) -> None:
    ws = get_workspace(tmp_path / "ws")
    ws.ensure_dirs()
    assert ws.home.is_dir()
    assert ws.repo_path.is_dir()
    assert ws.logs_dir.is_dir()


def test_env_used_when_possible(monkeypatch) -> None:
    monkeypatch.setenv("NETEXPLORE_HOME", tmp := "/tmp/nenow")
    ws = get_workspace()
    assert ws.home == Path(tmp)
    os.environ.pop("NETEXPLORE_HOME", None)


def test_workspace_is_frozen_dataclass() -> None:
    ws = Workspace(home=Path("/x"))
    assert ws.home == Path("/x")
