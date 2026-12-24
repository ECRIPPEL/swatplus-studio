"""Parser for ``codes.bsn`` — SWAT+ basin-wide algorithm switches.

Single-row file (like ``time.sim``): title, 25-column header, one value
row. Most columns are integer switches that select a numerical method
or toggle a model component; two are nullable string filenames
(``pet_file``, ``wq_file``) and ``atmo_dep`` is a short code string.

These switches directly affect calibration because changing an
algorithm re-shapes the response of the parameters in ``parameters.bsn``.

SWAT+ reads the value row positionally into ``type basin_control_codes``
(``read (107,*,iostat=eof) bsn_cc`` in basin_read_cc.f90) and skips the
header, so writers label the same slots differently. Columns are matched
by name through :func:`~swatplus_studio.parser._base.read_record`:

- SWAT+ Toolbox 3.0.4 writes the older labels ``rtu_wq``, ``rte_pest``,
  ``baseflo`` and ``abstr_init`` for slots 6, 11, 15 and 21 (the I/O
  docs page "codes.bsn" still uses them as page slugs for ``swift_out``,
  ``nostress``, ``lapse`` and ``gampt``); they are aliases.
- Slot 24 is ``i_fpwet`` in Fortran 61.0.1 and was renamed ``qual2e``
  (in-stream nutrient routing method) in 61.0.2; the SWAT+ Editor v4
  and the I/O docs write ``qual2e``. Same slot, so it is an alias too.
- ``idc_till`` (tillage method when ``carbon = 2``: 1 DSSAT, 2 EPIC,
  3 Kemanian, 4 DNDC) was appended in Fortran 61.0.2.61 and is written
  by SWAT+ Editor v4 for rev 62; it is optional.
"""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.parser._base import (
    LineReader,
    parse_int,
    parse_nullable_str,
    read_record,
)
from swatplus_studio.parser.models import ParsedFile

_HEADER: tuple[str, ...] = (
    "pet_file",
    "wq_file",
    "pet",
    "event",
    "crack",
    "swift_out",
    "sed_det",
    "rte_cha",
    "deg_cha",
    "wq_cha",
    "nostress",
    "cn",
    "c_fact",
    "carbon",
    "lapse",
    "uhyd",
    "sed_cha",
    "tiledrain",
    "wtable",
    "soil_p",
    "gampt",
    "atmo_dep",
    "stor_max",
    "i_fpwet",
    "gwflow",
)

# Other writers' labels for the same Fortran slot (see module docstring;
# basin_module.f90 at 61.0.1 L81 vs 61.0.2 L81 for ``i_fpwet``/``qual2e``).
_ALIASES: dict[str, tuple[str, ...]] = {
    "swift_out": ("rtu_wq",),
    "nostress": ("rte_pest",),
    "lapse": ("baseflo",),
    "gampt": ("abstr_init",),
    "i_fpwet": ("qual2e",),
}
# basin_module.f90 at 61.0.2.61 L69 / 62.0.1 L71: ``integer :: idc_till = 3``.
_OPTIONAL_INT_FIELDS: tuple[str, ...] = ("idc_till",)
_FILE = "codes.bsn"

_INT_FIELDS: tuple[str, ...] = (
    "pet",
    "event",
    "crack",
    "swift_out",
    "sed_det",
    "rte_cha",
    "deg_cha",
    "wq_cha",
    "nostress",
    "cn",
    "c_fact",
    "carbon",
    "lapse",
    "uhyd",
    "sed_cha",
    "tiledrain",
    "wtable",
    "soil_p",
    "gampt",
    "stor_max",
    "i_fpwet",
    "gwflow",
)


class CodesBsn(ParsedFile):
    """Contents of ``codes.bsn``: one record of algorithm switches."""

    pet_file: str | None
    wq_file: str | None
    pet: int
    event: int
    crack: int
    swift_out: int
    sed_det: int
    rte_cha: int
    deg_cha: int
    wq_cha: int
    nostress: int
    cn: int
    c_fact: int
    carbon: int
    lapse: int
    uhyd: int
    sed_cha: int
    tiledrain: int
    wtable: int
    soil_p: int
    gampt: int
    atmo_dep: str
    stor_max: int
    i_fpwet: int  # ``qual2e`` from Fortran 61.0.2 on (same slot)
    gwflow: int
    idc_till: int | None = None  # Fortran 61.0.2.61+ only


def parse_codes_bsn(path: Path) -> CodesBsn:
    """Parse a ``codes.bsn`` file into a :class:`CodesBsn` model."""
    reader = LineReader(path)
    title = reader.next().text
    by_name, value_line = read_record(
        reader,
        (*_HEADER, *_OPTIONAL_INT_FIELDS),
        path=path,
        file=_FILE,
        aliases=_ALIASES,
        optional=_OPTIONAL_INT_FIELDS,
    )
    ln = value_line.line_no

    int_values = {
        name: parse_int(by_name[name], path=path, line_no=ln, field=name) for name in _INT_FIELDS
    }
    idc_till_tok = by_name.get("idc_till")

    return CodesBsn(
        source_path=path,
        title=title,
        pet_file=parse_nullable_str(by_name["pet_file"]),
        wq_file=parse_nullable_str(by_name["wq_file"]),
        atmo_dep=by_name["atmo_dep"],
        idc_till=(
            None
            if idc_till_tok is None
            else parse_int(idc_till_tok, path=path, line_no=ln, field="idc_till")
        ),
        **int_values,
    )
