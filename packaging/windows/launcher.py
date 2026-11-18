"""Launcher of the portable SWAT+ai app for Windows (``SWATplus-ai.exe``).

A desktop window, with no browser and no console. The app opens with the
project used last (or the folder given on the command line), or with
none; the project box in the sidebar opens another one through the
Windows folder dialog, which this window provides to the UI
(``window.pywebview.api.pick_folder``). The API runs on a free local
port in a background thread, and the UI shows in the app's own window:
pywebview on the Microsoft Edge WebView2 runtime that ships with Windows
10 and 11. Closing the window stops SWAT+ai.

What a console would show goes to
``%LOCALAPPDATA%\\SWATplus-ai\\SWATplus-ai.log``, and the last project
to ``last_project.txt`` next to it; errors are shown in a message box.
"""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import socket
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uvicorn
    from fastapi import FastAPI

_TITLE = "SWAT+ai"
_PREFERRED_PORT = 8765
_START_TIMEOUT_S = 60.0
# MessageBoxW flags.
_MB_ICONERROR = 0x10


def _bundle_dir() -> Path:
    """Folder holding the bundled files (``ui/``), frozen or not."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _app_dir() -> Path:
    folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SWATplus-ai"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _log_path() -> Path:
    return _app_dir() / "SWATplus-ai.log"


def _last_project_file() -> Path:
    return _app_dir() / "last_project.txt"


def _redirect_output() -> None:
    """A windowed executable has no console: write stdout and stderr to the log."""
    stream = _log_path().open("a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream
    print(f"\n--- SWAT+ai started {time.strftime('%Y-%m-%d %H:%M:%S')}")


def _error(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, _TITLE, _MB_ICONERROR)


def _last_project() -> Path | None:
    try:
        text = _last_project_file().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    folder = Path(text) if text else None
    return folder if folder is not None and folder.is_dir() else None


def _exports_dir() -> Path | None:
    """``swatplusai/exports`` of the project open now (the one used last), created; else None."""
    folder = _last_project()
    if folder is None:
        return None
    from swatplus_ai.project_state import project_state_dir

    exports = project_state_dir(folder) / "exports"
    try:
        exports.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return exports


def _free_port() -> int:
    for port in (_PREFERRED_PORT, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return int(sock.getsockname()[1])
    raise RuntimeError("no free local port")


class _WindowApi:
    """What the UI can call through ``window.pywebview.api``.

    pywebview exposes every public attribute to the page, so the window
    is kept in ``_window``: exposing it would walk its .NET objects.
    """

    def __init__(self) -> None:
        self._window: Any = None

    def pick_folder(self, directory: str | None = None) -> str | None:
        import webview

        chosen = self._window.create_file_dialog(
            webview.FileDialog.FOLDER, directory=directory or ""
        )
        return str(chosen[0]) if chosen else None

    def pick_exe(self) -> str | None:
        import webview

        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Programs (*.exe)", "All files (*.*)")
        )
        return str(chosen[0]) if chosen else None

    def save_csv(self, filename: str, content: str) -> str | None:
        """Ask where to save ``content`` and write it; the dialog opens in the project's exports.

        The default folder is ``swatplusai/exports`` of the open project
        (created when missing). Returns the path written, or None when the
        dialog was closed.
        """
        import webview

        folder = _exports_dir()
        chosen = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(folder) if folder is not None else "",
            save_filename=filename,
            file_types=("CSV files (*.csv)", "All files (*.*)"),
        )
        if not chosen:
            return None
        path = Path(chosen[0] if isinstance(chosen, list | tuple) else chosen)
        if not path.suffix:
            path = path.with_suffix(".csv")
        path.write_text(content, encoding="utf-8")
        return str(path)

    def pick_csv(self) -> str | None:
        import webview

        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("CSV files (*.csv)", "All files (*.*)")
        )
        return str(chosen[0]) if chosen else None


def _build_app(folder: Path | None, window_api: _WindowApi) -> FastAPI:
    """The API app, built as ``swatplus-ai serve`` builds it, with ``folder`` open."""
    from swatplus_ai.api.server import allowed_hosts_for, create_app
    from swatplus_ai.llm.credentials import stored_backend
    from swatplus_ai.project_state import resolve_txtinout_dir

    def opened(path: Path) -> None:
        _last_project_file().write_text(str(path), encoding="utf-8")
        if window_api._window is not None:
            window_api._window.title = f"{_TITLE}: {path.name}"

    return create_app(
        None if folder is None else resolve_txtinout_dir(folder),
        static_dir=_bundle_dir() / "ui",
        allowed_hosts=allowed_hosts_for("127.0.0.1"),
        # The key stored in the Windows credential store, if any; without
        # one the AI buttons stay off until a key is given in the app.
        backend=stored_backend(),
        on_project_open=opened,
    )


def _start_server(app: FastAPI, port: int) -> tuple[uvicorn.Server, threading.Thread]:
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + _START_TIMEOUT_S
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.1)
    return server, thread


def main(argv: list[str]) -> int:
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        _redirect_output()
    from swatplus_ai.api.server import ProjectLoadError

    given = Path(argv[0]) if argv else None
    folder = given or _last_project()
    window_api = _WindowApi()
    try:
        app = _build_app(folder, window_api)
    except (ValueError, ProjectLoadError) as exc:
        print(f"cannot open {folder}: {exc}")
        if given is not None:
            _error(f"SWAT+ai cannot open\n{folder}\n\n{exc}")
        folder = None  # start with no project; the sidebar opens another one
        app = _build_app(None, window_api)
    else:
        if folder is not None:
            _last_project_file().write_text(str(folder), encoding="utf-8")

    port = _free_port()
    server, thread = _start_server(app, port)
    if not server.started:
        _error(f"The SWAT+ai server did not start. See the log:\n{_log_path()}")
        return 1

    import webview

    window_api._window = webview.create_window(
        _TITLE if folder is None else f"{_TITLE}: {folder.name}",
        f"http://127.0.0.1:{port}/",
        js_api=window_api,
        width=1440,
        height=900,
        min_size=(1024, 680),
        maximized=True,  # opens over the whole screen; the size above is for "Restore"
    )
    try:
        webview.start(gui="edgechromium")
    except Exception as exc:  # no WebView2 runtime, or it failed to start
        print(f"window failed: {exc!r}")
        _error(
            "SWAT+ai needs the Microsoft Edge WebView2 Runtime, which ships with "
            f"Windows 10 and 11.\n\n{exc}"
        )
        return 1
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
