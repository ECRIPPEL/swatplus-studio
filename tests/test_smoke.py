"""Smoke tests — verify the package imports and the CLI responds."""

from __future__ import annotations

from importlib.metadata import version

from typer.testing import CliRunner

from swatplus_studio import __version__
from swatplus_studio.cli import app


def test_version_matches_installed_metadata() -> None:
    # Single source of truth is pyproject.toml; __version__ must mirror
    # the installed distribution, not a hardcoded literal.
    assert __version__ == version("swatplus-studio")


def test_cli_version_command() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout
