"""Builders for synthetic SWAT+ daily / monthly output files (series tests).

The files copy the real layout: a title naming the build revision, a
whitespace-aligned ``.txt`` (or padded, comma-separated ``.csv`` with
CRLF line ends), one row per object per printed date, ``unit`` in
object order. Values are small numbers whose Fortran ``E15.4`` form is
exact, so tests can compare them with ``==``.
"""

from __future__ import annotations

import calendar
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from swatplus_studio.parser.outputs._base import STRICT_CORE, _dedupe_columns
from swatplus_studio.parser.outputs.aquifer_aa import COLUMNS as AQUIFER_COLUMNS
from swatplus_studio.parser.outputs.channel_sd_aa import COLUMNS as CHANNEL_SD_COLUMNS
from swatplus_studio.parser.outputs.channel_sdmorph_aa import COLUMNS as SDMORPH_COLUMNS

TITLE_61 = " TestBasin                 SWAT+ 2026-01-16        MODULAR Rev 2026.61.0.2.61"
TITLE_62 = " TestBasin                 SWAT+ 2026-06-15        MODULAR Rev 2026.62"

SDMORPH = list(_dedupe_columns(SDMORPH_COLUMNS))
CHANNEL_SD = list(_dedupe_columns(CHANNEL_SD_COLUMNS))
AQUIFER = list(_dedupe_columns(AQUIFER_COLUMNS))


@dataclass(frozen=True)
class Obj:
    unit: int
    gis_id: int
    name: str


CHANNELS = (Obj(1, 11, "cha001"), Obj(2, 12, "cha002"), Obj(3, 13, "cha003"))
AQUIFERS = (Obj(1, 21, "aqu001"), Obj(2, 22, "aqu002"))

Value = Callable[[str, Obj, int], float]


def default_value(column: str, obj: Obj, step: int) -> float:
    """``unit * 10 + step`` for flows, a column-specific constant otherwise."""
    if column in {"flo_out", "flo_cha"}:
        return obj.unit * 10 + step
    return float(len(column)) + obj.unit / 10


def raw_name(column: str) -> str:
    """Header label of a de-duplicated name (``deg_btm_2`` -> ``deg_btm``)."""
    return re.sub(r"_[23]$", "", column) if column.startswith(("null", "deg_")) else column


def unit_label(column: str) -> str:
    return f"u_{column}"


def fortran_e(value: float) -> str:
    """``E15.4``-style mantissa ``0.dddd`` (``0.2052E+01``)."""
    if value == 0:
        return "0.0000E+00"
    exp = math.floor(math.log10(abs(value))) + 1
    return f"{value / 10**exp:.4f}E{exp:+03d}"


def daily_dates(start: date, days: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(days)]


def month_ends(year: int, months: Sequence[int]) -> list[date]:
    return [date(year, m, calendar.monthrange(year, m)[1]) for m in months]


def rows_for(
    dates: Sequence[date],
    objects: Sequence[Obj],
    columns: Sequence[str],
    *,
    value: Value = default_value,
    number: Callable[[float], str] | None = None,
) -> list[list[str]]:
    """Token rows, time-major (every object on each date), in ``columns`` order.

    Numbers are written in the ``.txt`` ``E15.4`` form unless ``number``
    formats them (:func:`csv_number` for a CSV twin).
    """
    fmt = number or fortran_e
    rows = []
    for step, day in enumerate(dates):
        for obj in objects:
            ids = {
                "jday": str(day.timetuple().tm_yday),
                "mon": str(day.month),
                "day": str(day.day),
                "yr": str(day.year),
                "unit": str(obj.unit),
                "gis_id": str(obj.gis_id),
                "name": obj.name,
            }
            rows.append([ids[c] if c in ids else fmt(value(c, obj, step)) for c in columns])
    return rows


def write_txt(
    path: Path,
    columns: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    title: str = TITLE_61,
    units: Sequence[str] | None = None,
) -> Path:
    """Write a whitespace-aligned ``.txt`` output; ``columns`` are de-duplicated names.

    The units line has one token per physical column that is not
    ``null``, as SWAT+ writes it (identifiers and ``null`` get none).
    """
    if units is None:
        units = [
            unit_label(c)
            for c in columns
            if raw_name(c) not in STRICT_CORE and raw_name(c) != "null"
        ]
    header = "".join(f"{raw_name(c):>16}" for c in columns)
    lines = [title, header, " " * 66 + "".join(f"{u:>16}" for u in units)]
    lines += ["".join(f"{tok:>16}" for tok in row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_csv(
    path: Path,
    columns: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    title: str = TITLE_62,
) -> Path:
    """Write a CSV twin: padded header and units fields, padded name, CRLF.

    Build ``rows`` with ``rows_for(..., number=csv_number)``.
    """
    header = ",".join(f"{raw_name(c):>8} " for c in columns)
    units = ",".join(
        " " * 8 if raw_name(c) in STRICT_CORE or raw_name(c) == "null" else f"{unit_label(c):>12} "
        for c in columns
    )
    body = [
        ",".join(f"{tok:<16}" if c == "name" else tok for c, tok in zip(columns, row, strict=True))
        for row in rows
    ]
    path.write_bytes("\r\n".join([title, header, units, *body, ""]).encode("utf-8"))
    return path


def csv_number(value: float) -> str:
    """``G0.6``-like: 6 significant digits, no leading zero (``.596633E-01``)."""
    text = f"{value:.6G}"
    return text[1:] if text.startswith("0.") else text


def channel_sdmorph_day(folder: Path, *, days: int = 5, title: str = TITLE_61) -> Path:
    """3 channels x ``days`` days from 1980-01-01, canonical header."""
    rows = rows_for(daily_dates(date(1980, 1, 1), days), CHANNELS, SDMORPH)
    return write_txt(folder / "channel_sdmorph_day.txt", SDMORPH, rows, title=title)
