"""Parser for ``file.cio`` — the master file index for a SWAT+ project.

``file.cio`` tells SWAT+ which input files to read, grouped by section
(simulation, basin, climate, connect, ...). Each line looks like::

    section_name   file1   file2   ...   fileN

Unused slots are written as the literal string ``null``. The first line
also carries the SWAT+ engine version and editor version — we extract both
here because later, version-aware parsers will dispatch off
``swatplus_version`` to pick the right variant of each per-file parser.

**Sections are positional.** SWAT+ reads the file in
``readcio_read`` (``src/readcio_read.f90``, lines 24-85 at tag 61.0.2.61):
one list-directed ``read (107,*) name, in_<section>`` per line, in a fixed
order, with the label going into a throwaway ``name`` variable. The n-th
line after the title is therefore the n-th entry of :data:`CIO_SECTIONS`
whatever its label says. :meth:`FileCio.section` and
:meth:`FileCio.file_for` follow the same rule, and :func:`parse_file_cio`
records a drift when a label disagrees with its position.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.diagnostics.drift import DriftRecord, record_drift
from swatplus_studio.parser._base import (
    LineReader,
    UnsupportedSwatPlusVersionError,
    parse_nullable_str,
)
from swatplus_studio.parser.models import ParsedFile

# Example title written by SWAT+ editor:
#   "file.cio: written by SWAT+ editor v3.1.4 on 2026-03-18 10:50 for SWAT+ rev.61.0.2"
_SWATPLUS_REV_RE = re.compile(r"SWAT\+\s*rev\.?\s*(\S+)", re.IGNORECASE)
_EDITOR_RE = re.compile(r"SWAT\+\s*editor\s*v?(\S+)", re.IGNORECASE)
_VERSION_TRIPLE_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)")

# Supported floor — rev.60.x projects use enough different headers
# (``object.cnt`` ``mfl``, 24-column ``codes.bsn``, ``hydrology.hyd``
# ``harg_pet``) that trying to parse them would crash downstream anyway.
# The gate fails fast with a clear upgrade message.
MIN_SUPPORTED_SWATPLUS_REV: tuple[int, int, int] = (61, 0, 0)

_READCIO_REF = "https://github.com/swat-model/swatplus/blob/61.0.2.61/src/readcio_read.f90#L24-L85"

CIO_SECTIONS: tuple[str, ...] = (
    "simulation",  # in_sim
    "basin",  # in_basin
    "climate",  # in_cli
    "connect",  # in_con
    "channel",  # in_cha
    "reservoir",  # in_res
    "routing_unit",  # in_ru
    "hru",  # in_hru
    "exco",  # in_exco
    "recall",  # in_rec
    "dr",  # in_delr
    "aquifer",  # in_aqu
    "herd",  # in_herd
    "water_rights",  # in_watrts (rev.61.0.2), in_wallo (rev.61.0.2.61+)
    "link",  # in_link
    "hydrology",  # in_hyd
    "structural",  # in_str
    "hru_parm_db",  # in_parmdb
    "ops",  # in_ops
    "lum",  # in_lum
    "chg",  # in_chg
    "init",  # in_init
    "soils",  # in_sol
    "decision_table",  # in_cond
    "regions",  # in_regs
    "pcp_path",  # in_path_pcp
    "tmp_path",  # in_path_tmp
    "slr_path",  # in_path_slr
    "hmd_path",  # in_path_hmd
    "wnd_path",  # in_path_wnd
    "out_path",  # output directory (rev.61.0.2.61+)
)
"""``file.cio`` lines in the order ``readcio_read`` consumes them.

Labels are the ones SWAT+ Editor writes (identical in Editor v3.0.8,
v3.1.4 and v4.0.1 projects); the comment names the Fortran variable of
``input_file_module.f90`` that receives the line.
"""


@dataclass(frozen=True)
class CioSlot:
    """One file slot of ``file.cio``.

    ``index`` is 1-based, matching the component order of the Fortran
    derived type in ``input_file_module.f90``; ``default`` is that
    component's initial value, i.e. the name SWAT+ would use if the line
    were never read.
    """

    section: str
    index: int
    default: str


class FileCioSection(BaseModel):
    """One row of ``file.cio``: a section name and its ordered file slots."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    files: tuple[str | None, ...]  # None wherever the literal 'null' appeared
    line_no: int = 0  # 1-based line in file.cio; 0 when built by hand


class FileCio(ParsedFile):
    """Parsed ``file.cio`` — the master file index for a SWAT+ project."""

    swatplus_version: str | None
    editor_version: str | None
    sections: tuple[FileCioSection, ...]

    def section(self, name: str) -> FileCioSection | None:
        """Return the line SWAT+ reads as section ``name``, or None if absent.

        Lookup is positional (see :data:`CIO_SECTIONS`), like
        ``readcio_read``: a mislabelled line is still the section its
        position says it is.
        """
        if name not in CIO_SECTIONS:
            return None
        row = CIO_SECTIONS.index(name)
        return self.sections[row] if row < len(self.sections) else None

    def file_for(self, slot: CioSlot) -> str | None:
        """Return the file name SWAT+ reads for ``slot``, or None when it reads none.

        None covers a literal ``null``, a line shorter than the slot index
        and a missing line. SWAT+'s readers skip the file in all of these
        cases (e.g. ``res_read.f90`` lines 43-44:
        ``if (.not. i_exist .or. in_res%res == "null")``).
        """
        section = self.section(slot.section)
        if section is None or slot.index > len(section.files):
            return None
        return section.files[slot.index - 1]


def parse_swatplus_rev(version: str | None) -> tuple[int, int, int] | None:
    """Extract a ``(major, minor, patch)`` triple from a rev string.

    Returns ``None`` when the input is missing or doesn't start with
    three dot-separated integers — callers should then fail-open rather
    than reject the project, since an exotic or custom-build version
    shouldn't be silently blocked.
    """
    if not version:
        return None
    m = _VERSION_TRIPLE_RE.match(version.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def check_swatplus_version(file_cio: FileCio) -> None:
    """Reject projects written by a SWAT+ version older than the supported floor.

    Raises :class:`UnsupportedSwatPlusVersionError` for rev.60.x and older;
    silent for rev.61+ or when the version is unparseable (fail-open).
    """
    parsed = parse_swatplus_rev(file_cio.swatplus_version)
    if parsed is None:
        return
    if parsed < MIN_SUPPORTED_SWATPLUS_REV:
        raise UnsupportedSwatPlusVersionError(
            f"SWAT+ project version rev.{file_cio.swatplus_version} is not supported. "
            "SWAT+ Studio requires rev.61+ (SWAT+ Editor v3.0 or newer). "
            "Re-open the project in a newer editor and Save As to upgrade the format."
        )


def parse_file_cio(path: Path) -> FileCio:
    """Parse a ``file.cio`` file into a :class:`FileCio` model.

    A line whose label differs from the section its position maps to is
    recorded as a ``user_invalid`` drift: SWAT+ still reads it as the
    positional section, so a reordered or missing line shifts every
    later section onto the wrong files.
    """
    reader = LineReader(path)
    title = reader.next().text

    swat_m = _SWATPLUS_REV_RE.search(title)
    editor_m = _EDITOR_RE.search(title)

    sections: list[FileCioSection] = []
    while not reader.eof():
        line = reader.next()
        name, *files = line.tokens
        row = len(sections)
        if row < len(CIO_SECTIONS) and name.lower() != CIO_SECTIONS[row]:
            record_drift(
                DriftRecord(
                    file=path.name,
                    column=CIO_SECTIONS[row],
                    observed=name,
                    expected_by_fortran=(
                        f"line {line.line_no} is read as the {CIO_SECTIONS[row]!r} section; "
                        "readcio_read assigns lines by position and ignores the label"
                    ),
                    category="user_invalid",
                    source_ref=_READCIO_REF,
                )
            )
        sections.append(
            FileCioSection(
                name=name,
                files=tuple(parse_nullable_str(t) for t in files),
                line_no=line.line_no,
            )
        )

    return FileCio(
        source_path=path,
        title=title,
        swatplus_version=swat_m.group(1) if swat_m else None,
        editor_version=editor_m.group(1) if editor_m else None,
        sections=tuple(sections),
    )
