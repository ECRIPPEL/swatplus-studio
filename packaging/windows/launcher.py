"""Launcher of the portable SWAT+ai app for Windows (``SWATplus-ai.exe``).

A desktop window, with no browser and no console. Unless a folder is
given on the command line, a Windows folder dialog asks for the project
(a SWAT+ Editor project folder or its TxtInOut folder). The API then
runs on a free local port in a background thread, and the UI opens in
the app's own window: pywebview on the Microsoft Edge WebView2 runtime
that ships with Windows 10 and 11. Closing the window stops SWAT+ai.

What a console would show goes to
``%LOCALAPPDATA%\\SWATplus-ai\\SWATplus-ai.log``; errors are shown in a
message box.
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
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uvicorn
    from fastapi import FastAPI

_TITLE = "SWAT+ai"
_PREFERRED_PORT = 8765
_START_TIMEOUT_S = 60.0
# MessageBoxW flags and answer.
_MB_YESNO = 0x4
_MB_ICONERROR = 0x10
_MB_ICONINFORMATION = 0x40
_IDYES = 6


def _bundle_dir() -> Path:
    """Folder holding the bundled files (``ui/``), frozen or not."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _log_path() -> Path:
    folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SWATplus-ai"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "SWATplus-ai.log"


def _redirect_output() -> None:
    """A windowed executable has no console: write stdout and stderr to the log."""
    stream = _log_path().open("a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream
    print(f"\n--- SWAT+ai started {time.strftime('%Y-%m-%d %H:%M:%S')}")


def _message(text: str, *, error: bool = False, ask: bool = False) -> bool:
    """Show a message box; True when the user answers Yes."""
    flags = (_MB_ICONERROR if error else _MB_ICONINFORMATION) | (_MB_YESNO if ask else 0)
    return bool(ctypes.windll.user32.MessageBoxW(None, text, _TITLE, flags) == _IDYES)


def _pick_folder() -> Path | None:
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    chosen = filedialog.askdirectory(
        title="SWAT+ai: choose the SWAT+ project folder or its TxtInOut folder",
        mustexist=True,
    )
    root.destroy()
    return Path(chosen) if chosen else None


def _free_port() -> int:
    for port in (_PREFERRED_PORT, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return int(sock.getsockname()[1])
    raise RuntimeError("no free local port")


def _load_app(folder: Path) -> FastAPI:
    """The API app for ``folder``, built as ``swatplus-ai serve`` builds it."""
    from rich.console import Console

    from swatplus_ai.api.server import allowed_hosts_for, create_app
    from swatplus_ai.cli import _select_backend
    from swatplus_ai.project_state import resolve_txtinout_dir

    return create_app(
        resolve_txtinout_dir(folder),
        static_dir=_bundle_dir() / "ui",
        allowed_hosts=allowed_hosts_for("127.0.0.1"),
        backend=_select_backend(None, skip_llm=False, console=Console(file=sys.stdout)),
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

    folder = Path(argv[0]) if argv else _pick_folder()
    while True:
        if folder is None:
            return 0
        try:
            app = _load_app(folder)
            break
        except (ValueError, ProjectLoadError) as exc:
            print(f"cannot open {folder}: {exc}")
            if not _message(
                f"SWAT+ai cannot open\n{folder}\n\n{exc}\n\nChoose another folder?",
                error=True,
                ask=True,
            ):
                return 1
            folder = _pick_folder()

    port = _free_port()
    server, thread = _start_server(app, port)
    if not server.started:
        _message(f"The SWAT+ai server did not start. See the log:\n{_log_path()}", error=True)
        return 1

    import webview

    webview.create_window(
        f"{_TITLE}: {folder.name}",
        f"http://127.0.0.1:{port}/",
        width=1440,
        height=900,
        min_size=(1024, 680),
    )
    try:
        webview.start(gui="edgechromium")
    except Exception as exc:  # no WebView2 runtime, or it failed to start
        print(f"window failed: {exc!r}")
        _message(
            "SWAT+ai needs the Microsoft Edge WebView2 Runtime, which ships with "
            f"Windows 10 and 11.\n\n{exc}",
            error=True,
        )
        return 1
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
