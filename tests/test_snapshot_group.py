"""Tests for the M9 ``snapshot-group`` command (netexplore/cli + groups).

Like ``test_tui.py`` next door this module sticks to stdlib tooling only: the
group snapshot flow is synchronous (there is no pytest-asyncio plugin here, and
``asyncio.run`` is only needed for textual's Pilot in the TUI tests), so the
command is driven straight through the Typer ``CliRunner``.

The fixture builds a two-device group: the ``netexplore/group-dc1`` branch
carries facts sidecars for ``core-rtr01`` (in ``configs/``) and ``leaf-sw01``
(in ``head_facts/``), but the live inventory only contains ``core-rtr01``.
No real device is ever connected to -- netmiko is monkeypatched with a fake
connection returning a canned config.
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from typer.testing import CliRunner

from netexplore.cli.main import app
from netexplore.config.settings import Workspace
from netexplore.snapshot.git_store import GitStore

INVENTORY_YAML = """\
credentials:
  - name: main
    username: admin
    password_env: NETEXPLORE_TEST_PW
devices:
  - name: core-rtr01
    host: 10.0.0.1
    platform: cisco_ios
    creds: main
    site: dc1
"""

CONFIG_WITH_SECRETS = """\
Building configuration...

Current configuration : 4200 bytes
!
hostname core-rtr01
!
enable secret 5 $1$abc$secretHash
!
username admin privilege 15 secret 5 $1$abc$secretHash
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.0
!
end
"""

runner = CliRunner()


class _FakeConn:
    """Minimal netmiko connection returning a canned running config."""

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs

    def send_command(self, command: str) -> str:
        if command == "show running-config":
            return CONFIG_WITH_SECRETS
        return ""

    def disconnect(self) -> None:
        pass


def _facts_json(hostname: str, vendor: str = "Cisco") -> str:
    """A minimal stored-facts sidecar payload."""
    return json.dumps(
        {
            "facts": {"hostname": hostname, "vendor": vendor},
            "vlans": [],
            "neighbors": [],
            "interfaces": [],
        }
    )


def _git(repo: Path, *args: str) -> str:
    """Run a git command inside the snapshot store repo and return stdout."""
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _make_workspace(tmp_path: Path) -> Workspace:
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    workspace.inventory_path.write_text(INVENTORY_YAML, encoding="utf-8")

    repo = workspace.repo_path
    store = GitStore(repo)
    store.init_if_needed()
    store.commit("init")  # give the base branch a commit to branch from
    base = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")

    # The group branch carries facts for both devices; leaf-sw01 is a head-site
    # device whose facts live under head_facts/.
    _git(repo, "checkout", "-b", "netexplore/group-dc1")
    store.write_facts("core-rtr01", _facts_json("core-rtr01"))
    head_facts = repo / "head_facts"
    head_facts.mkdir(parents=True, exist_ok=True)
    (head_facts / "leaf-sw01.facts.json").write_text(_facts_json("leaf-sw01"), encoding="utf-8")
    store.commit("group: dc1 facts")

    _git(repo, "checkout", base)
    return workspace


def test_snapshot_group_all_runs_live_subset_and_writes_metadata(
    tmp_path: Path, monkeypatch
) -> None:
    from netexplore.snapshot import netmiko

    workspace = _make_workspace(tmp_path)
    monkeypatch.setenv("NETEXPLORE_TEST_PW", "cisco123")
    monkeypatch.setattr(netmiko, "ConnectHandler", _FakeConn)

    result = runner.invoke(app, ["snapshot-group", "--all", "--home", str(workspace.home)])
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    assert "group dc1" in out
    assert "1/2 device(s) live" in out  # only core-rtr01 exists in the inventory
    assert "core-rtr01: ok" in out  # the live device's snapshot succeeded
    assert "leaf-sw01" not in out  # the phantom head device is not connected to

    date = datetime.now(UTC).strftime("%Y%m%d")
    meta_path = workspace.runs_dir / f"dc1-{date}-00.json"
    assert meta_path.exists()
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    assert payload["name"] == f"dc1-{date}-00"
    assert payload["group"] == "dc1"
    assert payload["branch"] == "netexplore/group-dc1"
    assert payload["devices"] == ["core-rtr01", "leaf-sw01"]
    assert payload["live_devices"] == ["core-rtr01"]
    records = payload["records"]
    assert len(records) == 1
    assert records[0]["device"] == "core-rtr01"
    assert records[0]["outcome"] == "ok"
    assert records[0]["git_commit"] is not None


def test_snapshot_group_all_no_branches_fails(tmp_path: Path) -> None:
    workspace = Workspace(home=tmp_path / "home")
    workspace.ensure_dirs()
    workspace.inventory_path.write_text(INVENTORY_YAML, encoding="utf-8")
    GitStore(workspace.repo_path).init_if_needed()

    result = runner.invoke(app, ["snapshot-group", "--all", "--home", str(workspace.home)])
    assert result.exit_code == 1
    assert "no group branches found" in result.stderr


def test_snapshot_group_requires_exactly_one_of_group_or_all(tmp_path: Path) -> None:
    result = runner.invoke(app, ["snapshot-group", "--home", str(tmp_path / "nope")])
    assert result.exit_code == 2
    assert "exactly one of --group" in result.stderr

    both = runner.invoke(
        app, ["snapshot-group", "--group", "dc1", "--all", "--home", str(tmp_path / "nope")]
    )
    assert both.exit_code == 2
    assert "exactly one of --group" in both.stderr
