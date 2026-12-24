"""Launcher of the portable SWAT+ Studio app for Windows (``SWATplus-Studio.exe``).

A desktop window, with no browser and no console. A small splash window
(the name and the version) shows at once, while the app loads behind it:
the project used last (or the folder given on the command line), or
none. The splash closes when the main window is ready. The project box
in the sidebar opens another project through the Windows folder dialog,
which the main window provides to the UI
(``window.pywebview.api.pick_folder``). The API runs on a free local
port in a background thread, and the UI shows in the app's own window:
pywebview on the Microsoft Edge WebView2 runtime that ships with Windows
10 and 11. Closing the main window stops SWAT+ Studio.

What a console would show goes to
``%LOCALAPPDATA%\\SWATplus-ai\\SWATplus-ai.log``, and the last project
to ``last_project.txt`` next to it; errors are shown in a message box.
"""

from __future__ import annotations

import base64
import ctypes
import multiprocessing
import os
import secrets
import socket
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import uvicorn
    from fastapi import FastAPI

_TITLE = "SWAT+ Studio"
_PREFERRED_PORT = 8765
_START_TIMEOUT_S = 60.0
# The splash window, width by height in pixels.
_SPLASH_SIZE = (506, 313)
# Shown anyway after this long if the main window never reports it loaded.
_SPLASH_MAX_S = 120.0
# MessageBoxW flags.
_MB_ICONERROR = 0x10
# What the window may hand to the browser (see _only_web_links).
_WEB_SCHEMES = frozenset({"http", "https", "mailto"})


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
    print(f"\n--- SWAT+ Studio started {time.strftime('%Y-%m-%d %H:%M:%S')}")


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
    """``swatplus_studio_v1/exports`` of the project open now (the one used last), created; else None."""
    folder = _last_project()
    if folder is None:
        return None
    from swatplus_studio.project_state import project_exports_dir

    exports = project_exports_dir(folder)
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
        """The SWAT+ executable the user browses to; the dialog opens in the Editor's folder."""
        import webview

        from swatplus_studio.runner.project_run import editor_executables_folder

        editor = editor_executables_folder()
        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            directory=str(editor) if editor is not None else "",
            file_types=("Programs (*.exe)", "All files (*.*)"),
        )
        return str(chosen[0]) if chosen else None

    def save_csv(self, filename: str, content: str) -> str | None:
        """Ask where to save ``content`` and write it; the dialog opens in the project's exports.

        The default folder is ``swatplus_studio_v1/exports`` of the open project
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
        if path.suffix.lower() != ".csv":  # always a CSV, whatever name the page proposed
            path = path.with_name(f"{path.name}.csv")
        path.write_text(content, encoding="utf-8")
        return str(path)

    def pick_csv(self) -> str | None:
        import webview

        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("CSV files (*.csv)", "All files (*.*)")
        )
        return str(chosen[0]) if chosen else None


def _build_app(folder: Path | None, window_api: _WindowApi, token: str) -> FastAPI:
    """The API app, built as ``swatplus-studio serve`` builds it, with ``folder`` open.

    ``token`` is the session key: only the main window, which opens with it
    in its address, can use the API.
    """
    from swatplus_studio.api.server import allowed_hosts_for, create_app
    from swatplus_studio.llm.credentials import stored_backend
    from swatplus_studio.project_state import resolve_txtinout_dir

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
        session_token=token,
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


def _square_corners(window: Any) -> None:
    """Ask Windows 11 not to round the window's corners (no effect on Windows 10)."""
    try:
        hwnd = int(window.native.Handle.ToInt64())
        preference = ctypes.c_int(1)  # DWMWCP_DONOTROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(preference), ctypes.sizeof(preference)
        )
    except Exception as exc:  # an older Windows, or no native handle
        print(f"square corners: {exc!r}")


class _Point(ctypes.Structure):
    _fields_ = (("x", ctypes.c_long), ("y", ctypes.c_long))


def _screen_under_cursor() -> Any:
    """The screen the mouse is on (where the app was started), else the first one."""
    import webview

    screens = list(webview.screens)
    point = _Point()
    try:
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    except Exception:
        return screens[0] if screens else None
    for screen in screens:
        x0, y0 = screen.physical_x, screen.physical_y
        x1 = x0 + int(screen.width * screen.scale)
        y1 = y0 + int(screen.height * screen.scale)
        if x0 <= point.x < x1 and y0 <= point.y < y1:
            return screen
    return screens[0] if screens else None


def _font_face(weight: int) -> str:
    """An ``@font-face`` for the app's Geist at ``weight``, from the bundled UI ('' if absent)."""
    found = sorted((_bundle_dir() / "ui" / "assets").glob(f"geist-latin-{weight}-normal-*.woff2"))
    if not found:
        return ""
    data = base64.b64encode(found[0].read_bytes()).decode("ascii")
    return (
        f"@font-face {{ font-family: Geist; font-weight: {weight}; "
        f"src: url(data:font/woff2;base64,{data}) format('woff2'); }}"
    )


def _splash_html() -> str:
    """The splash page: SWAT+ Studio in the app's font and colours, and the version."""
    from swatplus_studio import __version__

    version = __version__.split("+")[0]
    return _SPLASH_HTML.replace("/*FONTS*/", _font_face(700) + _font_face(400)).replace(
        "VERSION", f"v{version}"
    )


class _Startup:
    """Loads the app behind the splash, then swaps the splash for the main window."""

    def __init__(self, given: Path | None, splash: Any) -> None:
        self._given = given
        self._splash = splash
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self.code = 0

    def run(self) -> None:
        """Called by pywebview in a thread of its own once the splash is up."""
        try:
            self._run()
        except Exception as exc:  # whatever fails, the splash must not stay forever
            print(f"startup failed: {exc!r}")
            _error(f"SWAT+ Studio could not start. See the log:\n{_log_path()}\n\n{exc}")
            self.code = 1
            self._splash.destroy()

    def _run(self) -> None:
        import webview

        from swatplus_studio.api.server import ProjectLoadError

        folder = self._given or _last_project()
        window_api = _WindowApi()
        token = secrets.token_urlsafe(32)
        try:
            app = _build_app(folder, window_api, token)
        except (ValueError, ProjectLoadError) as exc:
            print(f"cannot open {folder}: {exc}")
            if self._given is not None:
                _error(f"SWAT+ Studio cannot open\n{folder}\n\n{exc}")
            folder = None  # start with no project; the sidebar opens another one
            app = _build_app(None, window_api, token)
        else:
            if folder is not None:
                _last_project_file().write_text(str(folder), encoding="utf-8")

        port = _free_port()
        self._server, self._thread = _start_server(app, port)
        if not self._server.started:
            _error(f"The SWAT+ Studio server did not start. See the log:\n{_log_path()}")
            self.code = 1
            self._splash.destroy()
            return

        home = f"http://127.0.0.1:{port}/"
        main = webview.create_window(
            _TITLE if folder is None else f"{_TITLE}: {folder.name}",
            f"{home}#token={token}",
            js_api=window_api,
            width=1440,
            height=900,
            min_size=(1024, 680),
            maximized=True,  # opens over the whole screen; the size above is for "Restore"
            hidden=True,  # shown when its page has loaded, in place of the splash
        )
        assert main is not None
        window_api._window = main
        swapped = threading.Lock()

        def swap() -> None:
            if not swapped.acquire(blocking=False):
                return
            main.show()
            self._splash.destroy()

        # The guard goes on the WebView2 control once: as soon as the form
        # exists (create_window may have built it already), else when it shows.
        guarded = threading.Event()

        def guard() -> None:
            if not guarded.is_set() and getattr(main, "native", None) is not None:
                guarded.set()
                _guard_navigation(main, home)

        main.events.before_show += guard
        guard()
        main.events.loaded += swap
        main.events.loaded += lambda: _stay_home(main, home)
        timer = threading.Timer(_SPLASH_MAX_S, swap)
        timer.daemon = True
        timer.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def _only_web_links(event: str, args: tuple[Any, ...]) -> None:
    """An audit hook: the browser gets web links only.

    pywebview opens the links the window asks for (``target="_blank"``,
    ``window.open``) with Python's ``webbrowser``, which on Windows passes
    them to ``os.startfile``: a ``file:`` link to a program would run it.
    """
    if event == "webbrowser.open" and args:
        scheme = urllib.parse.urlsplit(str(args[0])).scheme.lower()
        if scheme not in _WEB_SCHEMES:
            raise PermissionError(
                f"SWAT+ Studio opens only web links in the browser, not {args[0]!r}"
            )


def _guard_navigation(window: Any, home: str) -> None:
    """Let only the app's own pages load in the window, from before they load.

    Hooked on the WebView2 control's ``NavigationStarting``, which comes
    before anything of the page is fetched: a navigation anywhere else is
    cancelled, and a web link opens in the system browser instead. So the
    bridge to Windows (``window.pywebview.api``) only ever runs on the
    app's origin. ``_stay_home`` stays as a second line.
    """
    try:
        control = window.native.browser.webview
    except AttributeError:
        print("navigation guard: no WebView2 control to guard")
        return

    def starting(_sender: Any, args: Any) -> None:
        url = str(args.Uri)
        if url.startswith(home):
            return
        args.Cancel = True
        print("navigation guard: kept the window on the app")
        if urllib.parse.urlsplit(url).scheme.lower() in ("http", "https"):
            import webbrowser

            webbrowser.open(url)

    control.NavigationStarting += starting


def _stay_home(window: Any, home: str) -> None:
    """Bring the window back to the app when a page from elsewhere loads in it.

    The UI opens every outside link in the browser, and ``_guard_navigation``
    cancels a navigation away before it loads; this is the fallback, so an
    outside page never keeps the window and its bridge to Windows.
    """
    try:
        url = window.get_current_url() or ""
        if not url.startswith(home):
            print(f"left the app for {url!r}; back to it")
            window.load_url(home)
    except Exception as exc:
        print(f"stay home: {exc!r}")


def main(argv: list[str]) -> int:
    multiprocessing.freeze_support()
    sys.addaudithook(_only_web_links)
    if getattr(sys, "frozen", False):
        _redirect_output()
    import webview

    width, height = _SPLASH_SIZE
    splash = webview.create_window(
        _TITLE,
        html=_splash_html(),
        width=width,
        height=height,
        # Centred on that screen by pywebview itself, in its logical pixels; the
        # Windows "centre screen" start lands off centre once the window is
        # scaled for the display.
        screen=_screen_under_cursor(),
        resizable=False,
        frameless=True,
        easy_drag=True,
    )
    assert splash is not None
    splash.events.shown += lambda: _square_corners(splash)
    startup = _Startup(Path(argv[0]) if argv else None, splash)
    try:
        webview.start(startup.run, gui="edgechromium")
    except Exception as exc:  # no WebView2 runtime, or it failed to start
        print(f"window failed: {exc!r}")
        _error(
            "SWAT+ Studio needs the Microsoft Edge WebView2 Runtime, which ships with "
            f"Windows 10 and 11.\n\n{exc}"
        )
        return 1
    finally:
        startup.stop()
    return startup.code


# The splash: the name, with "Studio" in the app's blue, and the version; nothing else.
_SPLASH_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><style>
/*FONTS*/
html, body { height: 100%; margin: 0; }
body { display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 6px; padding-bottom: 24px; box-sizing: border-box; background: #fff;
  border: 1px solid hsl(240 5.9% 90%); user-select: none; overflow: hidden;
  font-family: Geist, "Segoe UI Variable Display", "Segoe UI", system-ui, sans-serif; }
.name { font-size: 58px; font-weight: 700; letter-spacing: -0.035em; line-height: 1;
  color: hsl(240 10% 9%); }
.accent { color: hsl(222 68% 30%); font-size: 0.7em; }
.version { font-size: 20px; font-weight: 400; color: hsl(240 3.8% 52%); }
</style></head><body>
<div class="name">SWAT+ <span class="accent">Studio</span></div>
<div class="version">VERSION</div>
</body></html>
"""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
