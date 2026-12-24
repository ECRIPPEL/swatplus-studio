"""End-to-end integration tests for name-based output column mapping.

Drives the whole ``read_aa_output`` → ``map_columns_by_name`` →
``_build_dataframe`` chain through ``basin_nb_aa`` against synthetic
fixtures for the distinct failure modes that real projects (tested on
2026-04-21) showed before name-based mapping existed:

1. **Canonical**: header matches the schema 1:1. Proves the refactor
   didn't regress the happy path.
2. **Rev 2024 reordered + subset**: ``nuptake`` / ``puptake`` swapped
   and the optional ``plant_cov`` / ``mgt_ops`` tail absent. Proves
   values land in the canonical column regardless of writer order, the
   tail is absent from the DataFrame rather than NaN-filled, and the
   parser degrades gracefully across simulator revs without any drift
   emission.
3. **Unknown extra column**: header carries an ``xenriqueced`` token
   the canonical schema doesn't declare. Proves the parser emits a
   ``DriftRecord(category="unknown_column")`` per extra column rather
   than raising.
4. **Unrecognisable header**: every annual-average reader refuses a
   header without the seven row identifiers, through the same chain.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest

from swatplus_studio.diagnostics.drift import DriftRegistry
from swatplus_studio.parser.outputs._base import OutputParseError
from swatplus_studio.parser.outputs.aquifer_aa import parse_aquifer_aa
from swatplus_studio.parser.outputs.basin_ls_aa import parse_basin_ls_aa
from swatplus_studio.parser.outputs.basin_nb_aa import parse_basin_nb_aa
from swatplus_studio.parser.outputs.basin_wb_aa import parse_basin_wb_aa
from swatplus_studio.parser.outputs.channel_sdmorph_aa import parse_channel_sdmorph_aa
from swatplus_studio.parser.outputs.hru_ls_aa import parse_hru_ls_aa
from swatplus_studio.parser.outputs.hru_nb_aa import parse_hru_nb_aa
from swatplus_studio.parser.outputs.hru_pw_aa import parse_hru_pw_aa
from swatplus_studio.parser.outputs.hru_wb_aa import parse_hru_wb_aa
from swatplus_studio.parser.outputs.reservoir_aa import parse_reservoir_aa
from swatplus_studio.parser.outputs.wetland_aa import parse_wetland_aa

# Canonical order (as declared in the module's ``_CORE_HEADER``).
_CANONICAL_HEADER = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "grzn", "grzp", "lab_min_p", "act_sta_p",
    "fertn", "fertp", "fixn", "denit",
    "act_nit_n", "act_sta_n", "org_lab_p",
    "rsd_nitorg_n", "rsd_laborg_p",
    "no3atmo", "nh4atmo", "nuptake", "puptake",
    "gwsoiln", "gwsoilp",
)  # fmt: skip

# Swapped order: ``puptake`` appears before ``nuptake``. This emulates
# the difference seen between Rev 2026.61.0.2.61 and Rev 2024.61.0.2 in
# real projects tested on 2026-04-21.
_SWAPPED_HEADER = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
    "grzn", "grzp", "lab_min_p", "act_sta_p",
    "fertn", "fertp", "fixn", "denit",
    "act_nit_n", "act_sta_n", "org_lab_p",
    "rsd_nitorg_n", "rsd_laborg_p",
    "no3atmo", "nh4atmo", "puptake", "nuptake",   # <-- swapped
    "gwsoiln", "gwsoilp",
)  # fmt: skip

_META = ("365", "12", "31", "1989", "1", "1", "basin")


def _write_fixture(
    path: Path,
    *,
    title: str,
    header: tuple[str, ...],
    physical_values: tuple[str, ...],
) -> None:
    units = " ".join(["kg/ha"] * (len(header) - 7))
    # Basin nutrient rows carry identifiers + physical fields only
    # (``basin_output.f90`` format 104): no trailing block, and no values
    # under the header's ``plant_cov`` / ``mgt_ops`` labels.
    row = " ".join(_META + physical_values)
    path.write_text(
        f"{title}\n{' '.join(header)}\n{units}\n{row}\n",
        encoding="utf-8",
    )


def test_canonical_fixture_parses_with_full_shape(tmp_path: Path) -> None:
    """Baseline: header matches schema 1:1, all columns present."""
    physicals = tuple(f"{i}.0" for i in range(1, len(_CANONICAL_HEADER) - 7 + 1))
    p = tmp_path / "basin_nb_aa.txt"
    _write_fixture(
        p, title="canonical Rev 2026", header=_CANONICAL_HEADER, physical_values=physicals
    )

    with DriftRegistry() as reg:
        df = parse_basin_nb_aa(p)

    assert len(df) == 1
    assert df.iloc[0]["nuptake"] == pytest.approx(16.0)  # 16th physical
    assert df.iloc[0]["puptake"] == pytest.approx(17.0)
    assert reg.all() == ()


def test_rev2024_reordered_subset_parses_without_drift(tmp_path: Path) -> None:
    """Rev 2024 style: nuptake/puptake swapped, optional tail absent."""
    # Same numeric order, so puptake=16 (at header pos 22), nuptake=17.
    physicals = tuple(f"{i}.0" for i in range(1, len(_SWAPPED_HEADER) - 7 + 1))
    p = tmp_path / "basin_nb_aa.txt"
    _write_fixture(
        p, title="synthetic Rev 2024.61.0.2", header=_SWAPPED_HEADER, physical_values=physicals
    )

    with DriftRegistry() as reg:
        df = parse_basin_nb_aa(p)

    assert len(df) == 1
    # Values follow canonical names, not positions: nuptake gets the
    # value that sat under the 'nuptake' token (pos 23 in this header).
    assert df.iloc[0]["nuptake"] == pytest.approx(17.0)
    assert df.iloc[0]["puptake"] == pytest.approx(16.0)
    # Optional tail absent: DataFrame omits the columns entirely.
    assert "plant_cov" not in df.columns
    assert "mgt_ops" not in df.columns
    # No drift: a module-conditional reorder is spec-compliant.
    assert reg.all() == ()


def test_reordered_header_nuptake_puptake_values_follow_names(tmp_path: Path) -> None:
    """Swapped header: values must follow canonical names, not positions."""
    # Physicals keyed by canonical name. nuptake=77.7, puptake=11.1.
    values_by_name = {
        "grzn": "1.0",
        "grzp": "2.0",
        "lab_min_p": "3.0",
        "act_sta_p": "4.0",
        "fertn": "5.0",
        "fertp": "6.0",
        "fixn": "7.0",
        "denit": "8.0",
        "act_nit_n": "9.0",
        "act_sta_n": "10.0",
        "org_lab_p": "11.0",
        "rsd_nitorg_n": "12.0",
        "rsd_laborg_p": "13.0",
        "no3atmo": "14.0",
        "nh4atmo": "15.0",
        "nuptake": "77.7",
        "puptake": "11.1",
        "gwsoiln": "17.0",
        "gwsoilp": "18.0",
    }
    # Row follows the *swapped* header order, so puptake=11.1 comes
    # before nuptake=77.7 on disk.
    physical_tokens = tuple(values_by_name[name] for name in _SWAPPED_HEADER[7:])
    p = tmp_path / "basin_nb_aa.txt"
    _write_fixture(
        p,
        title="synthetic_nb Rev 2024.61.0.2 - swapped nuptake/puptake",
        header=_SWAPPED_HEADER,
        physical_values=physical_tokens,
    )

    with DriftRegistry() as reg:
        df = parse_basin_nb_aa(p)

    assert len(df) == 1
    row = df.iloc[0]
    # The proof: nuptake in the DataFrame matches the value that sat
    # under the ``nuptake`` header name, not under canonical position 22.
    assert row["nuptake"] == pytest.approx(77.7)
    assert row["puptake"] == pytest.approx(11.1)
    # Adjacent fields untouched.
    assert row["nh4atmo"] == pytest.approx(15.0)
    assert row["gwsoiln"] == pytest.approx(17.0)
    # A legitimate rev-to-rev reorder is spec-compliant: no drift raised.
    assert reg.all() == ()


def test_rev2024_header_without_plant_cov_mgt_ops_parses(tmp_path: Path) -> None:
    """Rev 2024 basin output omits the optional tail: DataFrame omits it too."""
    physical_tokens = tuple(["0.5"] * (len(_CANONICAL_HEADER) - 7))
    p = tmp_path / "basin_nb_aa.txt"
    _write_fixture(
        p,
        title="synthetic_nb Rev 2024 (no plant_cov/mgt_ops tail)",
        header=_CANONICAL_HEADER,
        physical_values=physical_tokens,
    )

    with DriftRegistry() as reg:
        df = parse_basin_nb_aa(p)

    assert len(df) == 1
    # Optional tail absent from DataFrame entirely, not NaN-filled.
    assert "plant_cov" not in df.columns
    assert "mgt_ops" not in df.columns
    # Every core column present and populated.
    assert df.iloc[0]["fertn"] == pytest.approx(0.5)
    assert df.iloc[0]["nuptake"] == pytest.approx(0.5)
    # Module-conditional optional absence must NOT be recorded as drift.
    assert reg.all() == ()


def test_unknown_extra_column_emits_drift_without_raising(tmp_path: Path) -> None:
    """Header carries a column the schema doesn't know: recorded as drift."""
    header_with_extra = (*_CANONICAL_HEADER, "xenriqueced")  # <-- extra, not in canonical
    physicals = tuple(f"{i}.0" for i in range(1, len(header_with_extra) - 7 + 1))
    p = tmp_path / "basin_nb_aa.txt"
    _write_fixture(
        p,
        title="synthetic Rev 2026 with extra column",
        header=header_with_extra,
        physical_values=physicals,
    )

    with DriftRegistry() as reg:
        df = parse_basin_nb_aa(p)

    # Parser didn't raise; DataFrame has only canonical columns.
    assert "xenriqueced" not in df.columns
    # Drift registry captured the extra.
    records = reg.all()
    assert len(records) == 1
    (rec,) = records
    assert rec.column == "xenriqueced"
    assert rec.category == "unknown_column"
    assert rec.file == "basin_nb_aa.txt"
    # ``observed`` samples the token at the unknown position from the first row.
    assert rec.observed == "20.0"


# One case per annual-average reader: the reader, its file name and the
# unit token repeated on the units line.
_CORE_CASES: list[tuple[Callable[[Path], pd.DataFrame], str, str]] = [
    (parse_aquifer_aa, "aquifer_aa.txt", "mm"),
    (parse_basin_ls_aa, "basin_ls_aa.txt", "mm"),
    (parse_basin_nb_aa, "basin_nb_aa.txt", "kg"),
    (parse_basin_wb_aa, "basin_wb_aa.txt", "mm"),
    (parse_channel_sdmorph_aa, "channel_sdmorph_aa.txt", "m"),
    (parse_hru_ls_aa, "hru_ls_aa.txt", "kg"),
    (parse_hru_nb_aa, "hru_nb_aa.txt", "kg"),
    (parse_hru_pw_aa, "hru_pw_aa.txt", "unit"),
    (parse_hru_wb_aa, "hru_wb_aa.txt", "mm"),
    (parse_reservoir_aa, "reservoir_aa.txt", "m3"),
    (parse_wetland_aa, "wetland_aa.txt", "m3"),
]


@pytest.mark.parametrize(
    ("parse", "filename", "unit"),
    _CORE_CASES,
    ids=[filename.removesuffix(".txt") for _, filename, _ in _CORE_CASES],
)
def test_header_without_row_identifiers_raises(
    tmp_path: Path, parse: Callable[[Path], pd.DataFrame], filename: str, unit: str
) -> None:
    # A header that doesn't carry all seven row-identifier columns
    # (``jday``..``name``) is unrecognizable as a SWAT+ output: the
    # strict_core check in ``map_columns_by_name`` raises before the
    # individual physical fields are even consulted.
    p = tmp_path / filename
    p.write_text(f"title\njday mon day WRONG\n{unit} {unit} {unit} {unit}\n1 2 3 4\n")
    with pytest.raises(OutputParseError, match="missing required core"):
        parse(p)
