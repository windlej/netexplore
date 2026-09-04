"""Git-backed snapshot store (stdlib ``subprocess`` + the ``git`` CLI).

Configs are stored as plain files under ``<repo>/configs/<device>.txt`` and
tracked in a dedicated git repository (``Workspace.repo_path``). Using git as
the source of truth gives us change history and vendor-free diffing for free.

Notes:

  * No third-party git library is used -- ``git`` is invoked as a subprocess.
  * :meth:`GitStore.commit` is idempotent: it only creates a commit when a
    preceding :meth:`GitStore.write` actually changed a stored config.
    ``--allow-empty`` commits are never used.
  * ``write`` only reports *content* changes, so secret rotation never changes
    a sanitized config and therefore never produces a commit.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

CONFIGS_DIRNAME = "configs"
HEAD_FACTS_DIRNAME = "head_facts"
GITIGNORE_FILENAME = ".gitignore"

#: Junk that would otherwise be committed accidentally into the snapshot repo.
DEFAULT_GITIGNORE = """\
# Netexplore snapshot repository
__pycache__/
*.py[cod]
*.tmp
*.swp
.DS_Store
.~lock.*
~$*
"""

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class GitStoreError(RuntimeError):
    """Raised when a git subprocess invocation fails."""


def safe_device_filename(name: str) -> str:
    """Sanitize a device name into a safe, deterministic snapshot filename."""
    safe = _UNSAFE_NAME.sub("_", name.strip()).lstrip(".")
    if not safe:
        raise GitStoreError(f"device name {name!r} yields an empty filename")
    return safe


class GitStore:
    """Manage the git snapshot repository on disk."""

    def __init__(self, repo_path: str | Path) -> None:
        self.repo_path = Path(repo_path).expanduser()
        self.configs_dir = self.repo_path / CONFIGS_DIRNAME

    @property
    def initialized(self) -> bool:
        """Whether a git repository already exists at ``repo_path``."""
        return (self.repo_path / ".git").exists()

    def init_if_needed(self) -> None:
        """Create the repo (and .gitignore) if it does not exist yet."""
        self.repo_path.mkdir(parents=True, exist_ok=True)
        if not self.initialized:
            self._git("init", "-q")
        gitignore = self.repo_path / GITIGNORE_FILENAME
        if not gitignore.exists():
            gitignore.write_text(DEFAULT_GITIGNORE, encoding="utf-8")
        self.configs_dir.mkdir(parents=True, exist_ok=True)

    def config_path(self, device_name: str) -> Path:
        """Return the on-disk path for a device's sanitized config."""
        return self.configs_dir / f"{safe_device_filename(device_name)}.txt"

    def facts_path(self, device_name: str) -> Path:
        """Return the on-disk path for a device's structured-facts sidecar."""
        return self.configs_dir / f"{safe_device_filename(device_name)}.facts.json"

    def show(self, device_name: str, rev: str) -> str:
        """Return a device's config at a git revision, or '' if absent.

        ``rev`` defaults to ``HEAD`` and == 'HEAD~1' answers 'one commit ago'.
        A missing file, revision, or uninitialized repo yields an empty string.
        """
        self.init_if_needed()
        rel = f"{CONFIGS_DIRNAME}/{safe_device_filename(device_name)}.txt"
        result = self._git("show", f"{rev}:{rel}", check=False)
        if result.returncode != 0:
            return ""
        return result.stdout

    def config_files(self, rev: str) -> set[str]:
        """Return the device names that have a config file at a revision."""
        self.init_if_needed()
        result = self._git(
            "ls-tree", "-r", "--name-only", rev, "--", CONFIGS_DIRNAME, check=False
        )
        if result.returncode != 0:
            return set()
        names: set[str] = set()
        for line in result.stdout.splitlines():
            rel = line.removeprefix(f"{CONFIGS_DIRNAME}/")
            if rel.endswith(".txt"):
                names.add(rel[: -len(".txt")])
        return names

    def changed_configs(self, rev_a: str, rev_b: str) -> dict[str, str]:
        """Return device name -> change status ('A'/'M'/'D') between revisions.

        Only ``*.txt`` config files are considered; facts sidecars and other
        files in ``configs/`` are ignored.
        """
        self.init_if_needed()
        result = self._git(
            "diff",
            "--name-status",
            rev_a,
            rev_b,
            "--",
            CONFIGS_DIRNAME,
            check=False,
        )
        if result.returncode != 0:
            return {}
        changes: dict[str, str] = {}
        for line in result.stdout.splitlines():
            if "\t" not in line:
                continue
            status, path = line.split("\t", 1)
            rel = path.removeprefix(f"{CONFIGS_DIRNAME}/")
            if rel.endswith(".txt"):
                changes[rel[: -len(".txt")]] = status[:1]
        return changes

    def log(
        self,
        device_name: str | None = None,
        *,
        max_count: int = 20,
    ) -> list[dict[str, str]]:
        """Return recent commits touching the configs/ dir (or one file).

        Each item maps commit/date/author/author_email/message.
        ``device_name=None`` lists history across the whole ``configs/`` tree.
        """
        self.init_if_needed()
        pathspec = (
            [CONFIGS_DIRNAME]
            if device_name is None
            else [f"{CONFIGS_DIRNAME}/{safe_device_filename(device_name)}.txt"]
        )
        fmt = "%H%x09%aI%x09%an%x09%ae%x09%s"
        cmd = [
            "log",
            f"--max-count={max_count}",
            "--date=iso-strict",
            f"--pretty=format:{fmt}",
            "--",
            *pathspec,
        ]
        result = self._git(*cmd, check=False)
        if result.returncode != 0:
            return []
        entries: list[dict[str, str]] = []
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 5:
                entries.append(
                    {
                        "commit": parts[0],
                        "date": parts[1],
                        "author": parts[2],
                        "author_email": parts[3],
                        "message": parts[4],
                    }
                )
        return entries

    def write(self, device_name: str, sanitized_config: str) -> bool:
        """Store a sanitized config; return True if the file content changed."""
        self.init_if_needed()
        path = self.config_path(device_name)
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == sanitized_config:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sanitized_config, encoding="utf-8")
        return True

    def write_facts(self, device_name: str, facts_json: str) -> bool:
        """Store a device's structured-facts sidecar; True if content changed."""
        self.init_if_needed()
        path = self.facts_path(device_name)
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == facts_json:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(facts_json, encoding="utf-8")
        return True

    def read_facts(self, device_name: str) -> dict[str, object] | None:
        """Return a device's stored facts sidecar as a dict, or None if absent."""
        path = self.facts_path(device_name)
        if not path.exists():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        return value if isinstance(value, dict) else None

    def list_facts_devices(self) -> list[str]:
        """Return the device names that have a ``.facts.json`` sidecar on disk."""
        self.init_if_needed()
        if not self.configs_dir.exists():
            return []
        names: list[str] = []
        for path in self.configs_dir.glob("*.facts.json"):
            names.append(path.name[: -len(".facts.json")])
        return sorted(names)

    def facts_files(self, rev: str) -> dict[str, list[str]]:
        """Return device name -> facts locations at a revision.

        Sidecars are stored as ``configs/<name>.facts.json``; head-site
        devices record their facts as ``head_facts/<name>.facts.json``. The
        value lists every directory the device has facts in at ``rev``, which
        is how M9 resolves a group's device membership from its branch.
        """
        self.init_if_needed()
        out: dict[str, list[str]] = {}
        for directory in (CONFIGS_DIRNAME, HEAD_FACTS_DIRNAME):
            result = self._git(
                "ls-tree", "-r", "--name-only", rev, "--", directory, check=False
            )
            if result.returncode != 0:
                continue
            for line in result.stdout.splitlines():
                rel = line.removeprefix(f"{directory}/")
                if rel.endswith(".facts.json"):
                    name = rel[: -len(".facts.json")]
                    out.setdefault(name, []).append(directory)
        return out

    def commit(self, message: str) -> str | None:
        """Commit pending changes and return the commit hash, or None if no
        changes are staged."""
        self.init_if_needed()
        self._git("add", "-A")
        diff = self._git("diff", "--cached", "--quiet", check=False)
        if diff.returncode == 0:
            return None
        self._git("commit", "-m", message)
        return self.head()

    def head(self) -> str | None:
        """Return the current HEAD commit hash, or None if no commits exist."""
        if not self.initialized:
            return None
        rev = self._git("rev-parse", "--verify", "--quiet", "HEAD", check=False)
        head = rev.stdout.strip()
        return head or None

    def branches(self) -> list[str]:
        """Return local branch short names (e.g. ``main``, ``netexplore/group-dc1``)."""
        self.init_if_needed()
        result = self._git(
            "for-each-ref", "--format=%(refname:short)", "refs/heads", check=False
        )
        if result.returncode != 0:
            return []
        return [branch for branch in result.stdout.splitlines() if branch]

    def node_info(self, rev: str) -> dict[str, str] | None:
        """Return metadata for a git revision, or None if it does not resolve.

        The returned dict maps ``commit``/``date``/``author``/``subject`` so
        callers can render human-readable diff headers for any revision.
        """
        if not self.initialized:
            return None
        fmt = "%H%x09%aI%x09%an%x09%s"
        result = self._git(
            "log", "-1", "--date=iso-strict", f"--pretty=format:{fmt}", rev, check=False
        )
        if result.returncode != 0:
            return None
        parts = result.stdout.split("\t")
        if len(parts) != 4:
            return None
        return {
            "commit": parts[0],
            "date": parts[1],
            "author": parts[2],
            "subject": parts[3],
        }

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        cmd = ["git", "-C", str(self.repo_path), *args]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if check and result.returncode != 0:
            stderr = result.stderr.strip()
            raise GitStoreError(f"git {' '.join(args)} failed: {stderr or 'unknown error'}")
        return result
