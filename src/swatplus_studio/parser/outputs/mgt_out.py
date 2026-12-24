"""Streaming reader for ``mgt_out.txt``, the log of management operations.

SWAT+ writes one list-directed line per operation it carries out
(``mgt_sched.f90``, tag 61.0.2.61, the ``write (2612, *)`` statements):
``hru year month day <name> <operation> <values...>``, after a title, a
header and a units line. ``<name>`` is the plant, tillage, fertilizer or
operation name; ``<operation>`` is a label such as ``PLANT``,
``HARV/KILL`` or ``RESET WEIR HEIGHT (m)`` (some labels hold blanks, so it
runs up to the first number). The values depend on the operation; for
the plant operations they are:

* ``PLANT``, ``TRANSPLANT``, ``PLANT_ALREADY_GROWING``: base heat units,
  accumulated heat units, soil water, plant biomass, surface residue,
  soil NO3, soil P, LAI, potential LAI (L116-129).
* ``HARVEST``, ``KILL``, ``HARV/KILL``: the same first seven, with the
  biomass taken before the operation, then the yield and five stress
  sums (L211-215, L238-242, L308-312). On a ``KILL`` line the yield is
  that of the last harvest, not of the kill.

The file runs to tens of MB on a basin-scale run (URU: 41 MB, 163k
lines), so :func:`iter_mgt_out` yields one :class:`MgtEvent` at a time.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from swatplus_studio.parser.outputs._base import OutputParseError

PLANT_OPERATIONS: Final = frozenset({"PLANT", "TRANSPLANT", "PLANT_ALREADY_GROWING"})
HARVEST_OPERATIONS: Final = frozenset({"HARVEST", "HARV/KILL"})
"""Operations whose yield value belongs to the operation itself."""

_HEADER_LINES: Final = 3

# Value positions on plant and harvest lines (see the module docstring).
_BIOMASS: Final = 3
_YIELD: Final = 7


@dataclass(frozen=True, slots=True)
class MgtEvent:
    """One operation SWAT+ carried out on one HRU."""

    hru: int
    year: int
    month: int
    day: int
    name: str
    operation: str
    values: tuple[float, ...]
    line_no: int

    @property
    def biomass(self) -> float | None:
        """Plant biomass (kg/ha) on a plant or harvest line, else ``None``."""
        if self.operation in PLANT_OPERATIONS or self.operation in HARVEST_OPERATIONS:
            return self.values[_BIOMASS] if len(self.values) > _BIOMASS else None
        return None

    @property
    def yield_kg_ha(self) -> float | None:
        """Yield (kg/ha) of a ``HARVEST`` or ``HARV/KILL`` line, else ``None``."""
        if self.operation in HARVEST_OPERATIONS and len(self.values) > _YIELD:
            return self.values[_YIELD]
        return None


def iter_mgt_out(path: Path) -> Iterator[MgtEvent]:
    """Yield the operations of ``mgt_out.txt`` in file order.

    Raises :class:`OutputParseError` with the line number for a line whose
    first four fields are not integers, that has no operation label, or
    whose values are not numbers.
    """
    path = Path(path)
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line_no, line in enumerate(fh, start=1):
            if line_no <= _HEADER_LINES:
                continue
            tokens = line.split()
            if not tokens:
                continue
            if len(tokens) < 6:
                raise OutputParseError(
                    path, line_no, f"expected at least 6 fields, found {len(tokens)}"
                )
            try:
                hru, year, month, day = (int(t) for t in tokens[:4])
            except ValueError as exc:
                raise OutputParseError(path, line_no, f"unreadable date or HRU ({exc})") from exc
            rest = tokens[5:]
            label: list[str] = []
            while rest and not _is_number(rest[0]):
                label.append(rest.pop(0))
            if not label:
                raise OutputParseError(path, line_no, "no operation label after the name")
            try:
                values = tuple(float(t) for t in rest)
            except ValueError as exc:
                raise OutputParseError(path, line_no, f"unreadable value ({exc})") from exc
            yield MgtEvent(hru, year, month, day, tokens[4], " ".join(label), values, line_no)


def _is_number(token: str) -> bool:
    try:
        float(token)
    except ValueError:
        return False
    return True


__all__ = ["HARVEST_OPERATIONS", "PLANT_OPERATIONS", "MgtEvent", "iter_mgt_out"]
