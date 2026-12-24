"""Parser for ``res_rel.dtl`` — reservoir / wetland release decision tables.

Thin wrapper over :func:`parse_decision_tables`. Each table encodes a
volume-/season-driven release policy keyed by ``name``. See
:mod:`swatplus_studio.parser.inputs._decision_table` for the shared grammar.
"""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.parser.inputs._decision_table import DecisionTable, parse_decision_tables
from swatplus_studio.parser.models import ParsedFile

# SWAT+ reads exactly the declared number of tables.
_COUNT_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/dtbl_res_read.f90#L39-L45"
)


class ResRelDtl(ParsedFile):
    """Contents of a ``res_rel.dtl`` file."""

    tables: tuple[DecisionTable, ...]

    def by_name(self, name: str) -> DecisionTable | None:
        for t in self.tables:
            if t.name == name:
                return t
        return None


def parse_res_rel_dtl(path: Path) -> ResRelDtl:
    """Parse a ``res_rel.dtl`` file into a :class:`ResRelDtl` model."""
    title, tables = parse_decision_tables(path, file="res_rel.dtl", source_ref=_COUNT_SOURCE_REF)
    return ResRelDtl(source_path=path, title=title, tables=tables)
