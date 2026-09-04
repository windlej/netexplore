"""Smoke tests for the package and CLI wiring (M0 scaffold)."""

from __future__ import annotations

from typer.testing import CliRunner

from netexplore import PROJECT_NAME, __version__
from netexplore.cli.main import app

runner = CliRunner()


def test_metadata() -> None:
    assert PROJECT_NAME == "netexplore"
    assert __version__  # non-empty


def test_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert f"netexplore {__version__}" in result.output


def test_no_args_shows_help() -> None:
    result = runner.invoke(app, [])
    assert "Usage: netexplore" in result.output
    assert "Commands" in result.output
    assert "version" in result.output
