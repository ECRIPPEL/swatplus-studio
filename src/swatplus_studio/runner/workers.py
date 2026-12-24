"""Worker folders: one copy of a TxtInOut per parallel SWAT+ process.

Each worker holds its own copy of the project's input files and runs
the executable with the worker as its working directory, so parallel runs
never share a file. Copies, not hardlinks, by default: SWAT+ opens its
inputs for reading and writing, and on Windows two processes started
together on hardlinked inputs (one physical file) failed at start-up
(URU, Intel build 61.0.2.61: 1 of 2 and 3 of 4 runs, exit code 47).
``link=True`` keeps hardlinks for setups where they are known to work.
Output files of earlier runs are left out, and so are files SWAT+ never
reads that projects often keep in TxtInOut (archives, executables,
documents, images, databases: URU keeps 33 MB of archives there).
``file.cio`` is written fresh
with its ``chg`` line naming ``calibration.cal`` (slot 2, ``in_chg%cal_upd`` in ``readcio_read.f90``),
so each run's parameter file is read.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Final

CALIBRATION_CAL: Final = "calibration.cal"

# fort.<unit>: what Fortran writes for a unit no file was opened on
_OUTPUT_NAME = re.compile(r"_(day|mon|yr|aa)\.(txt|csv)$|\.out$|^fort\.\d+$", re.IGNORECASE)
_OUTPUT_FILES: Final = frozenset({"mgt_out.txt", "files_out.out"})
_NOT_READ_SUFFIXES: Final = frozenset(
    {".zip", ".rar", ".7z", ".gz", ".tar", ".exe", ".dll", ".pdf", ".doc", ".docx", ".xls"}
    | {".xlsx", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".sqlite", ".db", ".bak"}
)
_CHG_LABEL: Final = "chg"
_CAL_UPD_SLOT: Final = 2


def is_output_file(name: str) -> bool:
    """True for SWAT+ output files (``*_day.txt``, ``*_aa.csv``, ``*.out``, ``mgt_out.txt``...)."""
    return name.lower() in _OUTPUT_FILES or _OUTPUT_NAME.search(name) is not None


def is_input_file(name: str) -> bool:
    """True for the files a worker copies: not an output, not an archive, program or document."""
    return not is_output_file(name) and Path(name).suffix.lower() not in _NOT_READ_SUFFIXES


@dataclass(frozen=True)
class WorkerSetup:
    path: Path
    linked: int
    copied: int


def prepare_worker(source: Path, worker: Path, *, link: bool = False) -> WorkerSetup:
    """Create ``worker`` from the input files of ``source`` (a TxtInOut folder).

    An existing worker is refreshed: missing inputs are added and
    ``file.cio`` is rewritten; outputs from its earlier runs stay until
    SWAT+ overwrites them. Sub-folders of ``source`` are not copied.
    """
    source, worker = Path(source), Path(worker)
    if not (source / "file.cio").is_file():
        raise FileNotFoundError(f"no file.cio in {source}")
    worker.mkdir(parents=True, exist_ok=True)
    linked = copied = 0
    for entry in sorted(source.iterdir()):
        if not entry.is_file() or not is_input_file(entry.name) or entry.name == "file.cio":
            continue
        target = worker / entry.name
        if target.exists():
            continue
        if link:
            try:
                os.link(entry, target)
                linked += 1
                continue
            except OSError:
                pass  # another drive or no link support: copy
        shutil.copy2(entry, target)
        copied += 1
    _write_file_cio(source / "file.cio", worker / "file.cio")
    return WorkerSetup(path=worker, linked=linked, copied=copied)


def _write_file_cio(source: Path, target: Path) -> None:
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines):
        tokens = line.split()
        if tokens and tokens[0] == _CHG_LABEL:
            if len(tokens) <= _CAL_UPD_SLOT:
                raise ValueError(f"{source}: the chg line has no slot {_CAL_UPD_SLOT}")
            tokens[_CAL_UPD_SLOT] = CALIBRATION_CAL
            lines[i] = "".join(f"{t:<18}" for t in tokens).rstrip()
            break
    else:
        raise ValueError(f"{source}: no chg line")
    target.unlink(missing_ok=True)  # never write through a hardlink
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


__all__ = ["CALIBRATION_CAL", "WorkerSetup", "is_input_file", "is_output_file", "prepare_worker"]
