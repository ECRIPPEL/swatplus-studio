"""Parser for ``basin_crop_yld_yr.txt``: harvested area and yield per plant and year.

SWAT+ writes one row per basin plant at the end of every simulated year,
warm-up years included (``time_control.f90``, the loop after the daily
loop, tag 61.0.2.61): ``year``, ``plant_no``, ``plant_name``,
``harv_area(ha)``, ``yld(t)``, ``yld(t/ha)``. Each harvest operation adds
the HRU's area and ``yield (kg/ha) x area / 1000`` to its plant's totals
(``mgt_sched.f90`` L291-293), so the area is summed over harvests, not a
land area, and a positive area with a zero yield means a harvest ran and
removed nothing. The values are list-directed (``write (5100,*)``):
separated by blanks, with no units line.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pandas as pd

from swatplus_studio.parser.outputs._base import OutputParseError

COLUMNS: Final = ("year", "plant_no", "plant_name", "harv_area_ha", "yield_t", "yield_t_ha")
"""Column names of the parsed frame, in file order."""

_HEADER_FIRST: Final = "year"


def parse_basin_crop_yld(path: Path) -> pd.DataFrame:
    """Read ``basin_crop_yld_yr.txt`` (or ``_aa``, same layout) into a DataFrame.

    Raises :class:`OutputParseError` with the line number for a missing
    header or a row that does not have six fields of the right types.
    """
    path = Path(path)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 2 or not lines[1].split() or lines[1].split()[0] != _HEADER_FIRST:
        raise OutputParseError(path, 2, f"expected a header starting with {_HEADER_FIRST!r}")
    rows: list[tuple[int, int, str, float, float, float]] = []
    for line_no, line in enumerate(lines[2:], start=3):
        tokens = line.split()
        if not tokens:
            continue
        if len(tokens) != len(COLUMNS):
            raise OutputParseError(
                path, line_no, f"expected {len(COLUMNS)} fields, found {len(tokens)}"
            )
        try:
            rows.append(
                (
                    int(tokens[0]),
                    int(tokens[1]),
                    tokens[2],
                    float(tokens[3]),
                    float(tokens[4]),
                    float(tokens[5]),
                )
            )
        except ValueError as exc:
            raise OutputParseError(path, line_no, f"unreadable value ({exc})") from exc
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    frame.attrs["title"] = lines[0].strip()
    return frame


__all__ = ["COLUMNS", "parse_basin_crop_yld"]
