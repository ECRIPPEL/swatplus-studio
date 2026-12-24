"""Build the portable SWAT+ Studio folder and zip for Windows.

Run from the repository root, with PyInstaller pinned:

    uv run --with pyinstaller==6.22.3 --with pywebview==6.2.1 python packaging/windows/build.py --out C:/SWAT

pywebview (with pythonnet) gives the app its own window and is needed
only here, not by the ``swatplus-studio`` package. The script builds the UI
(``pnpm -C ui build``, skipped with ``--skip-ui``), freezes
``launcher.py`` with PyInstaller as a windowed app into
``<out>/SWATplus-Studio/``
(``SWATplus-Studio.exe`` plus its ``_internal`` folder) and zips that folder
as ``<out>/SWATplus-Studio-<version>-win64.zip``. PyInstaller's work files
go to the system temporary folder (``--work`` for another). Keep
``--out`` outside a synced folder (Dropbox): the folder holds a few
hundred MB.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_NAME = "SWATplus-Studio"

_README = """\
SWAT+ Studio {version} (portable, Windows 64-bit)

Run SWATplus-Studio.exe. SWAT+ Studio opens in its own window with the project you
used last, or with none. To open a project, click the project box at the top
of the sidebar and choose the folder: a SWAT+ Editor project folder or its
TxtInOut folder. Closing the window stops SWAT+ Studio. It needs the Microsoft
Edge WebView2 Runtime, which ships with Windows 10 and 11.

You can also give the folder on the command line:
    SWATplus-Studio.exe C:\\SWAT\\MyProject

If Windows shows "Windows protected your PC", click "More info" and "Run
anyway". To avoid the message, right-click the downloaded zip before
extracting it, choose Properties, tick "Unblock" and click OK. When the
message offers only "Don't run" (a computer whose policy allows no
exception), unblock the extracted folder from PowerShell, with the
folder's own path:
    Get-ChildItem -Path "C:\\SWAT\\SWATplus-Studio" -Recurse | Unblock-File

SWAT+ Studio keeps everything it writes for a project (project.json, the last
setup check, logs, caches, calibrations) in a swatplus_studio_v1 folder inside the
project's TxtInOut.
The app's own log is %LOCALAPPDATA%\\SWATplus-ai\\SWATplus-ai.log.
https://github.com/ECRIPPEL/swatplus-studio
"""


def _version() -> str:
    with (_REPO / "pyproject.toml").open("rb") as fh:
        return str(tomllib.load(fh)["project"]["version"])


def _build_ui() -> None:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        sys.exit("pnpm not found; install it or pass --skip-ui with a built ui/dist/")
    subprocess.run([pnpm, "-C", str(_REPO / "ui"), "build"], check=True)


def _freeze(out: Path, work: Path) -> Path:
    import PyInstaller.__main__

    ui_dist = _REPO / "ui" / "dist"
    if not (ui_dist / "index.html").is_file():
        sys.exit(f"no UI build in {ui_dist}; run without --skip-ui")
    PyInstaller.__main__.run(
        [
            str(_REPO / "packaging" / "windows" / "launcher.py"),
            "--name",
            _NAME,
            "--onedir",
            "--windowed",
            # The capybara, on the exe in Explorer and the taskbar.
            "--icon",
            str(_REPO / "packaging" / "windows" / "capybara.ico"),
            "--noconfirm",
            "--clean",
            "--distpath",
            str(out),
            "--workpath",
            str(work),
            "--specpath",
            str(work),
            "--paths",
            str(_REPO / "src"),
            # Rule YAMLs, prompt templates and every check module (the
            # engine finds checks by import side effect).
            "--collect-data",
            "swatplus_studio",
            "--collect-submodules",
            "swatplus_studio",
            # The AI assistant (SWAT+ai): its instructions are data files too.
            "--collect-data",
            "swatplus_ai",
            "--collect-submodules",
            "swatplus_ai",
            # uvicorn picks its loop, protocol and lifespan modules at run time.
            "--collect-submodules",
            "uvicorn",
            # The window: pywebview, its WebView2 DLLs, and pythonnet.
            "--collect-all",
            "webview",
            "--collect-all",
            "pythonnet",
            "--collect-all",
            "clr_loader",
            # The API key store: keyring finds its Windows backend through its
            # package metadata (entry points).
            "--copy-metadata",
            "keyring",
            "--collect-submodules",
            "keyring",
            # The version the app shows comes from its own package metadata.
            "--copy-metadata",
            "swatplus-studio",
            "--add-data",
            f"{ui_dist}{';' if sys.platform == 'win32' else ':'}ui",
        ]
    )
    return out / _NAME


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="output folder (not synced)")
    parser.add_argument("--skip-ui", action="store_true", help="use the existing ui/dist/")
    parser.add_argument(
        "--work",
        type=Path,
        default=Path(tempfile.gettempdir()) / "swatplus-studio-pyinstaller",
        help="PyInstaller work folder",
    )
    args = parser.parse_args()
    out: Path = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    version = _version()

    if not args.skip_ui:
        _build_ui()
    folder = _freeze(out, args.work.resolve())
    (folder / "README.txt").write_text(_README.format(version=version), encoding="utf-8")
    archive = shutil.make_archive(
        str(out / f"{_NAME}-{version}-win64"), "zip", root_dir=out, base_dir=_NAME
    )
    size_mb = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6
    print(f"folder: {folder} ({size_mb:.0f} MB)")
    print(f"zip:    {archive}")


if __name__ == "__main__":
    main()
