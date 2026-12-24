"""Tests for the streaming ``mgt_out.txt`` reader."""

from __future__ import annotations

from pathlib import Path

import pytest

from swatplus_studio.parser.outputs import OutputParseError
from swatplus_studio.parser.outputs.mgt_out import iter_mgt_out

HEADER = (
    " basin SWAT+ 2026-01-16        MODULAR Rev 2026.61.0.2.61\n"
    "         hru        year         mon         day crop/fert/pest operation  phubase\n"
    "         ---         ---         ---         ---       ---         ---       deg_c\n"
)
PLANT = (
    "  7669  1976  2  12 corn50   PLANT  0.146  0.0  274.59  0.0  4583.1  1566.8  126.4  0.0  6.0\n"
)
HARV = (
    "  8169  1976  3  15 barl100  HARV/KILL  0.256  0.0  263.0  10127.9  6308.1  2250.8"
    "  121.9  3248.6  0.0  0.0  0.0  0.0  0.0\n"
)
WEIR = "    12  1977  1   1 wet01    RESET WEIR HEIGHT (m)  0.35\n"


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "mgt_out.txt"
    path.write_text(HEADER + body, encoding="utf-8")
    return path


def test_reads_events_with_their_values(tmp_path: Path) -> None:
    plant, harvest, weir = iter_mgt_out(_write(tmp_path, PLANT + HARV + "\n" + WEIR))
    assert (plant.hru, plant.year, plant.month, plant.day) == (7669, 1976, 2, 12)
    assert (plant.name, plant.operation, plant.line_no) == ("corn50", "PLANT", 4)
    assert plant.biomass == 0.0
    assert plant.yield_kg_ha is None
    assert harvest.operation == "HARV/KILL"
    assert harvest.biomass == pytest.approx(10127.9)
    assert harvest.yield_kg_ha == pytest.approx(3248.6)
    # Labels may hold blanks; they run up to the first number.
    assert (weir.operation, weir.values) == ("RESET WEIR HEIGHT (m)", (0.35,))
    assert weir.biomass is None


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("  1  1976  2\n", "expected at least 6 fields"),
        ("  x  1976  2  12 corn PLANT 0.1\n", "unreadable date or HRU"),
        ("  1  1976  2  12 corn 0.1 0.2\n", "no operation label"),
        ("  1  1976  2  12 corn PLANT 0.1 abc 0.2\n", "unreadable value"),
    ],
)
def test_malformed_lines_name_the_line(tmp_path: Path, line: str, message: str) -> None:
    with pytest.raises(OutputParseError, match=f":4: {message}"):
        list(iter_mgt_out(_write(tmp_path, line)))
