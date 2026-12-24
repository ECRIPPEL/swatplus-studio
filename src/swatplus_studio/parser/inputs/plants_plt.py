"""Parser for ``plants.plt``, the SWAT+ plant parameter database.

One row per plant (crop, tree, grass), referenced by name from the plant
communities in ``plant.ini`` and from the plant / harvest operations.
The file carries 53 parameter columns plus a trailing ``description``
(SWAT+ Editor v3.1.4, rev 61.0.2). All of them are declared below so a
standard file records no unknown-column drift, but only the fields the
rules use are kept: ``name``, ``plnt_typ`` (``warm_annual``,
``cold_annual``, ``perennial``, tuber types...), ``days_mat`` (days to
maturity; 0 means the year's heat units, ``plant_init.f90``),
``harv_idx`` (the potential harvest index), ``lai_pot`` (the potential
maximum leaf area index) and ``lai_min`` (the minimum leaf area index of
a perennial during dormancy).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import Line, parse_float, read_table
from swatplus_studio.parser.models import ParsedFile, RowsByName

_FILE = "plants.plt"
_HEADER: tuple[str, ...] = (
    "name", "plnt_typ", "gro_trig", "nfix_co", "days_mat", "bm_e", "harv_idx", "lai_pot",
    "frac_hu1", "lai_max1", "frac_hu2", "lai_max2", "hu_lai_decl", "dlai_rate", "can_ht_max",
    "rt_dp_max", "tmp_opt", "tmp_base", "frac_n_yld", "frac_p_yld", "frac_n_em", "frac_n_50",
    "frac_n_mat", "frac_p_em", "frac_p_50", "frac_p_mat", "harv_idx_ws", "usle_c_min",
    "stcon_max", "vpd", "frac_stcon", "ru_vpd", "co2_hi", "bm_e_hi", "plnt_decomp", "lai_min",
    "bm_tree_acc", "yrs_mat", "bm_tree_max", "ext_co", "leaf_tov_mn", "leaf_tov_mx",
    "bm_dieoff", "rt_st_beg", "rt_st_end", "plnt_pop1", "frac_lai1", "plnt_pop2", "frac_lai2",
    "frac_sw_gro", "aeration", "rsd_pctcov", "rsd_covfac", "description",
)  # fmt: skip


class PlantsPltRow(BaseModel):
    """The plant parameters the rules read."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    plnt_typ: str
    days_mat: float
    harv_idx: float
    lai_pot: float
    lai_min: float


class PlantsPlt(ParsedFile, RowsByName):
    """Contents of a ``plants.plt`` file."""

    rows: tuple[PlantsPltRow, ...]


def parse_plants_plt(path: Path) -> PlantsPlt:
    """Parse a ``plants.plt`` file into a :class:`PlantsPlt` model."""
    title, rows = read_table(
        path,
        _HEADER,
        lambda line, idx_map: _parse_row(line, idx_map=idx_map, path=path),
        file=_FILE,
    )
    return PlantsPlt(source_path=path, title=title, rows=rows)


def _parse_row(line: Line, *, idx_map: dict[str, int], path: Path) -> PlantsPltRow:
    tokens = line.tokens
    ln = line.line_no
    return PlantsPltRow(
        name=tokens[idx_map["name"]],
        plnt_typ=tokens[idx_map["plnt_typ"]],
        days_mat=parse_float(tokens[idx_map["days_mat"]], path=path, line_no=ln, field="days_mat"),
        harv_idx=parse_float(tokens[idx_map["harv_idx"]], path=path, line_no=ln, field="harv_idx"),
        lai_pot=parse_float(tokens[idx_map["lai_pot"]], path=path, line_no=ln, field="lai_pot"),
        lai_min=parse_float(tokens[idx_map["lai_min"]], path=path, line_no=ln, field="lai_min"),
    )


__all__ = ["PlantsPlt", "PlantsPltRow", "parse_plants_plt"]
