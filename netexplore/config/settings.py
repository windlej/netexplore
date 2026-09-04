"""Workspace and path resolution for netexplore data.

A *workspace* is a directory holding:
  * ``inventory.yaml``        - device inventory (M1)
  * ``repo/``                 - the git snapshot repository (M3)
  * ``netexplore.db``         - SQLite catalog (M7)
  * ``runs/``                 - per-run snapshot-group metadata (M9)

The workspace resolves from (in priority order):
  1. the ``--home`` CLI option / explicit argument,
  2. the ``NETEXPLORE_HOME`` environment variable,
  3. ``~/.netexplore``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_HOME_DIR = Path("~/.netexplore").expanduser()
ENV_HOME = "NETEXPLORE_HOME"
INVENTORY_FILENAME = "inventory.yaml"
REPO_DIRNAME = "repo"
DB_FILENAME = "netexplore.db"
LOGS_DIRNAME = "logs"
RUNS_DIRNAME = "runs"


def default_home() -> Path:
    """Resolve the workspace directory, honoring $NETEXPLORE_HOME."""
    env = os.environ.get(ENV_HOME)
    if env:
        return Path(env).expanduser()
    return DEFAULT_HOME_DIR


@dataclass(frozen=True)
class Workspace:
    """Computed paths for a netexplore workspace."""

    home: Path

    @property
    def inventory_path(self) -> Path:
        return self.home / INVENTORY_FILENAME

    @property
    def repo_path(self) -> Path:
        return self.home / REPO_DIRNAME

    @property
    def db_path(self) -> Path:
        return self.home / DB_FILENAME

    @property
    def logs_dir(self) -> Path:
        return self.home / LOGS_DIRNAME

    @property
    def runs_dir(self) -> Path:
        return self.home / RUNS_DIRNAME

    def ensure_dirs(self) -> None:
        """Create the workspace directory tree if needed."""
        self.home.mkdir(parents=True, exist_ok=True)
        self.repo_path.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)


def get_workspace(home: str | Path | None = None) -> Workspace:
    """Build a Workspace from an explicit path, env var, or the default."""
    if home is not None:
        return Workspace(home=Path(home).expanduser())
    return Workspace(home=default_home())
