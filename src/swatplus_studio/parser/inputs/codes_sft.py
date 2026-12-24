"""Parser for ``codes.sft`` — soft-calibration enable flags.

Single-row file: title line, then a header of 8 module names
(``hyd landscape plnt sed nut ch_sed ch_nut res``), then a single
row of 8 y/n flags indicating whether that module participates in
soft calibration.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import ConfigDict

from swatplus_studio.parser._base import (
    LineReader,
    parse_yn,
    read_record,
)
from swatplus_studio.parser.models import ParsedFile

_FIELDS: tuple[str, ...] = (
    "hyd",
    "landscape",
    "plnt",
    "sed",
    "nut",
    "ch_sed",
    "ch_nut",
    "res",
)
_FILE = "codes.sft"


class CodesSft(ParsedFile):
    """Contents of a ``codes.sft`` file — one flag per soft-cal module."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    hyd: bool
    landscape: bool
    plnt: bool
    sed: bool
    nut: bool
    ch_sed: bool
    ch_nut: bool
    res: bool


def parse_codes_sft(path: Path) -> CodesSft:
    """Parse a ``codes.sft`` file into a :class:`CodesSft` model."""
    reader = LineReader(path)
    title = reader.next().text
    # calsoft_read_codes.f90 reads the value row positionally into ``cal_codes``.
    by_name, value_line = read_record(reader, _FIELDS, path=path, file=_FILE)
    values = {
        name: parse_yn(by_name[name], path=path, line_no=value_line.line_no, field=name)
        for name in _FIELDS
    }
    return CodesSft(source_path=path, title=title, **values)
