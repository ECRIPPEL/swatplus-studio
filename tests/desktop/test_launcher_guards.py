"""The desktop window's guards, with stand-ins for pywebview and WebView2.

Only the app's own pages load in the window (the navigation is cancelled
before anything of another page loads, so the bridge to Windows never runs
elsewhere); a web link goes to the system browser instead. What the
packaged window does is checked by hand on Windows (see the release notes).
"""

from __future__ import annotations

import importlib.util
import webbrowser
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

LAUNCHER = Path(__file__).parents[2] / "packaging" / "windows" / "launcher.py"
HOME = "http://127.0.0.1:8765/"


def _launcher() -> ModuleType:
    spec = importlib.util.spec_from_file_location("swatplusai_launcher", LAUNCHER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Control:
    """WebView2's control: ``NavigationStarting += handler``."""

    def __init__(self) -> None:
        self.handlers: list[Any] = []

    @property
    def NavigationStarting(self) -> Any:  # the .NET event's name
        return self

    @NavigationStarting.setter
    def NavigationStarting(self, _value: Any) -> None:
        pass

    def __iadd__(self, handler: Any) -> _Control:
        self.handlers.append(handler)
        return self

    def navigate(self, url: str) -> bool:
        """Whether the navigation to ``url`` goes ahead."""
        args = SimpleNamespace(Uri=url, Cancel=False)
        for handler in self.handlers:
            handler(None, args)
        return not args.Cancel


def _window(control: _Control) -> Any:
    return SimpleNamespace(native=SimpleNamespace(browser=SimpleNamespace(webview=control)))


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: seen.append(url) or True)
    return seen


def test_only_the_apps_pages_load_in_the_window(opened: list[str]) -> None:
    control = _Control()
    _launcher()._guard_navigation(_window(control), HOME)
    assert control.navigate(f"{HOME}#token=abc")
    assert control.navigate(f"{HOME}evaluation?source=last")
    assert not control.navigate("https://example.org/page")
    assert opened == ["https://example.org/page"], "a web link goes to the browser"
    assert not control.navigate("http://127.0.0.1:9999/")  # another local server
    assert not control.navigate("http://127.0.0.1:87650/")  # not the app's port
    assert not control.navigate("file:///C:/Windows/System32/calc.exe")
    assert not control.navigate("javascript:alert(1)")
    assert opened == [
        "https://example.org/page",
        "http://127.0.0.1:9999/",
        "http://127.0.0.1:87650/",
    ]


def test_a_window_without_the_webview2_control_still_opens(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _launcher()._guard_navigation(SimpleNamespace(native=None), HOME)
    assert "navigation guard" in capsys.readouterr().out
