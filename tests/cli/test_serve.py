"""Tests for ``swatplus-studio serve`` CLI wiring.

We can't actually start uvicorn inside pytest without either blocking
the test or leaking a port/thread — the things worth pinning here are:

* ``--help`` documents the flags (regression guard against a typer
  dropdown rename breaking the docs).
* With fastapi/uvicorn installed the command reaches ``uvicorn.run``
  and we can assert ``create_app`` was built with the right inputs.
* Without fastapi/uvicorn installed we exit 1 with a concrete install
  hint — a raw ``ModuleNotFoundError`` is bad UX.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from swatplus_studio.cli import app as root_app

# Typer forces Rich styling when GITHUB_ACTIONS is set, so on CI the help
# text carries ANSI escape codes between characters of option names.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def test_serve_help_lists_host_port_static_dir() -> None:
    runner = CliRunner()
    result = runner.invoke(root_app, ["serve", "--help"])
    assert result.exit_code == 0, result.output
    output = _ANSI.sub("", result.output)
    assert "--host" in output
    assert "--port" in output
    assert "--static-dir" in output


def test_serve_calls_uvicorn_run_with_create_app(
    minimal_project_path: Path,
) -> None:
    runner = CliRunner()
    captured: dict[str, Any] = {}

    def _fake_run(app_instance: Any, *, host: str, port: int, log_level: str) -> None:
        captured["app"] = app_instance
        captured["host"] = host
        captured["port"] = port
        captured["log_level"] = log_level

    import uvicorn

    with patch.object(uvicorn, "run", _fake_run):
        result = runner.invoke(
            root_app,
            [
                "serve",
                str(minimal_project_path),
                "--host",
                "127.0.0.1",
                "--port",
                "9999",
            ],
        )

    assert result.exit_code == 0, result.output
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 9999
    assert captured["log_level"] == "info"
    # The handed app should look like a FastAPI instance (has a `routes`
    # attribute) — a cheap structural check that avoids importing FastAPI
    # into the test when the module under test already did.
    assert hasattr(captured["app"], "routes")


def _serve_with_fake_uvicorn(args: list[str]) -> tuple[Any, dict[str, Any]]:
    """Run ``serve`` with ``uvicorn.run`` replaced; return the result and its kwargs."""
    captured: dict[str, Any] = {}

    def _fake_run(app_instance: Any, **kwargs: Any) -> None:
        captured["app"] = app_instance
        captured.update(kwargs)

    import uvicorn

    with patch.object(uvicorn, "run", _fake_run):
        result = CliRunner().invoke(root_app, ["serve", *args])
    return result, captured


def _has_trusted_host_middleware(app_instance: Any) -> bool:
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    return any(m.cls is TrustedHostMiddleware for m in app_instance.user_middleware)


def test_serve_guards_host_header_on_loopback(minimal_project_path: Path) -> None:
    result, captured = _serve_with_fake_uvicorn([str(minimal_project_path)])
    assert result.exit_code == 0, result.output
    assert captured["host"] == "127.0.0.1"
    assert _has_trusted_host_middleware(captured["app"])


def test_serve_skips_host_guard_on_non_loopback_bind(minimal_project_path: Path) -> None:
    result, captured = _serve_with_fake_uvicorn([str(minimal_project_path), "--host", "0.0.0.0"])
    assert result.exit_code == 0, result.output
    assert not _has_trusted_host_middleware(captured["app"])


def test_serve_rejects_missing_static_dir(minimal_project_path: Path, tmp_path: Path) -> None:
    missing = tmp_path / "dist"
    result, captured = _serve_with_fake_uvicorn(
        [str(minimal_project_path), "--static-dir", str(missing)]
    )
    # Typer's own path validation: usage error, server never started.
    assert result.exit_code == 2
    assert "app" not in captured


def test_serve_mounts_existing_static_dir(minimal_project_path: Path, tmp_path: Path) -> None:
    static = tmp_path / "dist"
    static.mkdir()
    result, captured = _serve_with_fake_uvicorn(
        [str(minimal_project_path), "--static-dir", str(static)]
    )
    assert result.exit_code == 0, result.output
    assert any(getattr(r, "name", None) == "ui" for r in captured["app"].routes)


def test_serve_exits_cleanly_when_project_cannot_be_parsed(minimal_project_path: Path) -> None:
    cio = minimal_project_path / "file.cio"
    body = cio.read_text(encoding="utf-8").split("\n", 1)[1]
    cio.write_text(
        "file.cio: written by SWAT+ editor v2.1.3 on 2022-11-10 for SWAT+ rev.60.5.4\n" + body,
        encoding="utf-8",
    )
    result, captured = _serve_with_fake_uvicorn([str(minimal_project_path)])
    assert result.exit_code == 1
    assert "app" not in captured
    assert "cannot load the SWAT+ project" in result.output
    assert "rev.60.5.4" in result.output
    assert "Traceback" not in result.output


def test_serve_exits_with_install_hint_when_fastapi_missing(
    minimal_project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulate ``pip install swatplus-studio`` without the ``serve`` extra."""
    runner = CliRunner()

    real_import = __import__

    def _blocking_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "uvicorn" or name.startswith("swatplus_studio.api.server"):
            raise ImportError(f"blocked for test: {name}")
        return real_import(name, *args, **kwargs)

    # Evict any cached import so the ``try: import uvicorn`` path re-runs.
    monkeypatch.delitem(sys.modules, "uvicorn", raising=False)
    monkeypatch.delitem(sys.modules, "swatplus_studio.api.server", raising=False)
    monkeypatch.setattr("builtins.__import__", _blocking_import)

    result = runner.invoke(root_app, ["serve", str(minimal_project_path)])

    assert result.exit_code == 1
    # Typer prints stderr through Rich, which CliRunner merges into output.
    assert "swatplus-studio[serve]" in result.output
