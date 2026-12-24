"""Lazy queries over SWAT+ daily and monthly output files.

Daily and monthly outputs run to hundreds of MB (URU
``channel_sdmorph_day.txt``: 347 MB), so they are never loaded whole.
:attr:`TxtInOutProject.series <swatplus_studio.parser.txtinout.TxtInOutProject.series>`
returns a :class:`SeriesAccessor`; :meth:`SeriesAccessor.get` reads only
the three header lines of one file and returns an :class:`OutputSeries`
handle. The first call that needs rows converts the file to parquet
(:mod:`._convert`), cached in the project (:mod:`._cache`); queries then
read that parquet with pyarrow, filtered by object name, variable and
date, and return a small long-format DataFrame.

Files (:data:`SeriesName`), each ``_day`` / ``_mon``: ``channel_sd``,
``channel_sdmorph``, ``aquifer``, ``reservoir``, and the ``wb`` / ``nb``
/ ``ls`` / ``pw`` balances of ``hru``, ``lsunit`` and ``basin``. Their
writers use the ``_aa`` header types at every time step (V1), so the
column tables of the ``_aa`` readers apply unchanged. HRU rows end with
two text labels (``plant_cov``, ``mgt_ops``) outside the column table,
which are not stored; basin and landscape-unit rows stop before those
labels of the header they share with the HRU files. The ``hru_pw`` daily
file is written only when ``print.prt`` prints days at all
(``hru_output.f90``: the ``day_print`` and ``interval`` gate).

Upstream facts this module relies on (SWAT+ Fortran, tags 61.0.1,
61.0.2.61 and main; details and line numbers in
``dogfood/SLICE_B_VERIFY.md``):

* **Objects are selected by name** (``cha033``). ``unit`` is the
  object's 1-based row position in ``chandeg.con`` / ``aquifer.con``,
  which equals its ``id`` (V2: the writers print the loop index,
  ``sd_channel_output.f90`` L16, ``aquifer_output.f90`` L14);
  ``gis_id`` is the ``.con`` ``gis_id`` and often differs. Both stay
  columns.
* **Presence is discovered by name, never from ``print.prt``** (V4): the
  ``channel_sd`` daily flag writes ``channel_sd_day``,
  ``channel_sdmorph_day`` and ``sd_chanbud_day`` together
  (``header_sd_channel.f90`` L29 / L150 / L218), and older runs leave
  files behind. Rev 61.0.1 writes a header-only ``channel_sd_day.txt``
  even with the flag off (``header_sd_channel.f90`` A L27-54), so a file
  without a data line after its three header lines counts as absent and
  is listed in :attr:`SeriesAccessor.skipped`. Whether the run that
  wrote the folder's ``files_out.out`` listed a file is on
  :attr:`OutputSeries.listed_in_files_out`; unlisted files are not
  hidden, because a run that fails early lists nothing.
* **CSV twins** (V5) are read only when ``print.prt`` has
  ``csvout = y``, ``<stem>.csv`` exists and its title names revision 62
  or later: those print 6 significant digits (``G0.6``), more than the
  ``.txt``; rev 61 CSVs print 3 (``G0.3``), fewer. Otherwise the
  ``.txt`` is read.
* **Units** (V1): the ``.txt`` units line has no token for the
  identifier columns nor for ``channel_sd``'s three ``null`` columns
  (their unit is 15 blanks in ``hyd_header_units1``), and character
  positions drift, so units are assigned in order to the physical
  columns that are not ``null``. A CSV units line has one field per
  header column. When the counts do not reconcile, ``units`` stays
  empty and ``units_note`` says why.
* **Dates** (V6) come from each row's ``yr``, ``mon``, ``day``; monthly
  rows carry the month's last day. Do not assume a continuous index:
  warm-up years have no rows, the ``print.prt`` window and ``interval``
  thin daily files, and a final partial month has no row.
* For step 3 (V7, nothing built on it here): ``channel_sdmorph``
  ``geo_bf`` / ``aqu_in_mm`` are non-zero only with a ``file.cio``
  ``link`` aquifer-channel file, so Editor projects keep ``flo_cha`` x
  area. Monthly ``aquifer`` ``flo_cha`` is a monthly sum in mm, monthly
  ``channel_sdmorph`` ``flo_out`` a daily mean in m3/s
  (``aquifer_output.f90`` L31-34, ``sd_chanmorph_output.f90`` L31-32).

pyarrow's parquet reader is imported on the first query: ``check`` never
touches series.
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Final, Literal, get_args

import pandas as pd

from swatplus_studio.parser.outputs import _cache
from swatplus_studio.parser.outputs._base import (
    _MAX_HEADER_LINE_BYTES,
    STRICT_CORE,
    OutputHeader,
    OutputParseError,
    _dedupe_columns,
    map_columns_by_name,
    read_output_header,
)
from swatplus_studio.parser.outputs.aquifer_aa import COLUMNS as AQUIFER_COLUMNS
from swatplus_studio.parser.outputs.basin_ls_aa import COLUMNS as BASIN_LS_COLUMNS
from swatplus_studio.parser.outputs.basin_nb_aa import COLUMNS as BASIN_NB_COLUMNS
from swatplus_studio.parser.outputs.basin_pw_aa import COLUMNS as BASIN_PW_COLUMNS
from swatplus_studio.parser.outputs.basin_wb_aa import COLUMNS as BASIN_WB_COLUMNS
from swatplus_studio.parser.outputs.channel_sd_aa import COLUMNS as CHANNEL_SD_COLUMNS
from swatplus_studio.parser.outputs.channel_sdmorph_aa import COLUMNS as CHANNEL_SDMORPH_COLUMNS
from swatplus_studio.parser.outputs.hru_ls_aa import COLUMNS as HRU_LS_COLUMNS
from swatplus_studio.parser.outputs.hru_nb_aa import COLUMNS as HRU_NB_COLUMNS
from swatplus_studio.parser.outputs.hru_pw_aa import COLUMNS as HRU_PW_COLUMNS
from swatplus_studio.parser.outputs.hru_wb_aa import COLUMNS as HRU_WB_COLUMNS
from swatplus_studio.parser.outputs.reservoir_aa import COLUMNS as RESERVOIR_COLUMNS
from swatplus_studio.project_state import project_outputs_cache_dir

SeriesName = Literal[
    "channel_sd_day",
    "channel_sd_mon",
    "channel_sdmorph_day",
    "channel_sdmorph_mon",
    "aquifer_day",
    "aquifer_mon",
    "hru_pw_day",
    "hru_pw_mon",
    "hru_wb_day",
    "hru_wb_mon",
    "hru_nb_day",
    "hru_nb_mon",
    "hru_ls_day",
    "hru_ls_mon",
    "lsunit_wb_day",
    "lsunit_wb_mon",
    "lsunit_nb_day",
    "lsunit_nb_mon",
    "lsunit_ls_day",
    "lsunit_ls_mon",
    "lsunit_pw_day",
    "lsunit_pw_mon",
    "basin_wb_day",
    "basin_wb_mon",
    "basin_nb_day",
    "basin_nb_mon",
    "basin_ls_day",
    "basin_ls_mon",
    "basin_pw_day",
    "basin_pw_mon",
    "reservoir_day",
    "reservoir_mon",
]

SERIES_NAMES: Final[tuple[SeriesName, ...]] = get_args(SeriesName)

_COLUMNS: Final[dict[SeriesName, tuple[str, ...]]] = {
    "channel_sd_day": CHANNEL_SD_COLUMNS,
    "channel_sd_mon": CHANNEL_SD_COLUMNS,
    "channel_sdmorph_day": CHANNEL_SDMORPH_COLUMNS,
    "channel_sdmorph_mon": CHANNEL_SDMORPH_COLUMNS,
    "aquifer_day": AQUIFER_COLUMNS,
    "aquifer_mon": AQUIFER_COLUMNS,
    "hru_pw_day": HRU_PW_COLUMNS,
    "hru_pw_mon": HRU_PW_COLUMNS,
    "hru_wb_day": HRU_WB_COLUMNS,
    "hru_wb_mon": HRU_WB_COLUMNS,
    "hru_nb_day": HRU_NB_COLUMNS,
    "hru_nb_mon": HRU_NB_COLUMNS,
    "hru_ls_day": HRU_LS_COLUMNS,
    "hru_ls_mon": HRU_LS_COLUMNS,
    # Landscape units share the basin headers and row widths.
    "lsunit_wb_day": BASIN_WB_COLUMNS,
    "lsunit_wb_mon": BASIN_WB_COLUMNS,
    "lsunit_nb_day": BASIN_NB_COLUMNS,
    "lsunit_nb_mon": BASIN_NB_COLUMNS,
    "lsunit_ls_day": BASIN_LS_COLUMNS,
    "lsunit_ls_mon": BASIN_LS_COLUMNS,
    "lsunit_pw_day": BASIN_PW_COLUMNS,
    "lsunit_pw_mon": BASIN_PW_COLUMNS,
    "basin_wb_day": BASIN_WB_COLUMNS,
    "basin_wb_mon": BASIN_WB_COLUMNS,
    "basin_nb_day": BASIN_NB_COLUMNS,
    "basin_nb_mon": BASIN_NB_COLUMNS,
    "basin_ls_day": BASIN_LS_COLUMNS,
    "basin_ls_mon": BASIN_LS_COLUMNS,
    "basin_pw_day": BASIN_PW_COLUMNS,
    "basin_pw_mon": BASIN_PW_COLUMNS,
    "reservoir_day": RESERVOIR_COLUMNS,
    "reservoir_mon": RESERVOIR_COLUMNS,
}

# Every query returns these first; ``date`` is built at conversion.
_KEY_COLUMNS: Final = ("date", "name", "unit", "gis_id")

# Title line: ``write (u,*) bsn%name, prog`` with
# ``prog = " SWAT+ @TODAY@ MODULAR Rev @YEAR@.@SWAT_VERSION@"``
# (``main.f90.in`` C/M L27), e.g. ``MODULAR Rev 2026.62`` or
# ``MODULAR Rev 2026.61.0.2.61``; the group is the major revision.
_REVISION_RE = re.compile(r"MODULAR\s+Rev\s+\d+\.(\d+)")
_MIN_CSV_REVISION = 62  # ``G0.6`` CSV numbers from the 2026-04-21 upstream commit

_FILES_OUT = "files_out.out"
_HEADER_ONLY = "header only"


def series_cache_dir(txtinout: Path) -> Path:
    """Default parquet cache directory for the series of one TxtInOut folder.

    ``<TxtInOut>/swatplus_studio_v1/app/cache/outputs/TxtInOut/``: every TxtInOut,
    in an Editor project or not, keeps its own state folder (the
    ``TxtInOut`` level is the layout caches already had).
    """
    return project_outputs_cache_dir(Path(os.path.abspath(txtinout))) / "TxtInOut"


@dataclass(frozen=True)
class _Probe:
    source: Path | None  # the file to read, or None when absent
    skipped: str | None = None  # why an existing file counts as absent


class SeriesAccessor:
    """Daily / monthly output series of one output folder, opened on demand.

    Nothing is read when the accessor is built. :meth:`available`,
    :meth:`get` and :attr:`skipped` look at file names and at most the
    first four lines of each file; rows are read only by the first
    :class:`OutputSeries` call that needs them.
    """

    def __init__(self, folder: Path, *, csvout: bool, cache_dir: Path) -> None:
        self.folder = Path(folder)
        self.csvout = csvout
        self.cache_dir = Path(cache_dir)
        self._probes: dict[SeriesName, _Probe] = {}
        self._series: dict[SeriesName, OutputSeries] = {}
        self._files_out: frozenset[str] | None = None
        self._files_out_read = False

    def available(self) -> tuple[SeriesName, ...]:
        """The series whose file exists and holds at least one data row."""
        return tuple(name for name in SERIES_NAMES if self._probe(name).source is not None)

    @property
    def skipped(self) -> tuple[tuple[SeriesName, str], ...]:
        """``(series, reason)`` for files that exist but count as absent (``"header only"``)."""
        return tuple(
            (name, probe.skipped)
            for name in SERIES_NAMES
            if (probe := self._probe(name)).skipped is not None
        )

    def get(self, name: SeriesName) -> OutputSeries | None:
        """Open one series, reading its header only; ``None`` when it is absent.

        Memoised per series. Raises :class:`OutputParseError` when the
        header cannot be read or lacks a row-identifier column.
        """
        if name not in SERIES_NAMES:
            raise ValueError(f"unknown series {name!r}; expected one of {list(SERIES_NAMES)}")
        if name in self._series:
            return self._series[name]
        source = self._probe(name).source
        if source is None:
            return None
        series = OutputSeries(
            source,
            columns=_COLUMNS[name],
            cache_dir=self.cache_dir,
            stem=name,
            listed_in_files_out=self._listed(name, source),
        )
        self._series[name] = series
        return series

    def _probe(self, name: SeriesName) -> _Probe:
        probe = self._probes.get(name)
        if probe is None:
            source = self._source(name)
            if source is None:
                probe = _Probe(None)
            elif _header_only(source):
                probe = _Probe(None, _HEADER_ONLY)
            else:
                probe = _Probe(source)
            self._probes[name] = probe
        return probe

    def _source(self, name: SeriesName) -> Path | None:
        if self.csvout:
            csv = self.folder / f"{name}.csv"
            if csv.is_file() and _csv_revision(csv) >= _MIN_CSV_REVISION:
                return csv
        txt = self.folder / f"{name}.txt"
        return txt if txt.is_file() else None

    def _listed(self, name: SeriesName, source: Path) -> bool | None:
        if not self._files_out_read:
            self._files_out = _read_files_out(self.folder / _FILES_OUT)
            self._files_out_read = True
        if self._files_out is None:
            return None
        # ``files_out.out`` gets one line per file the run opened (e.g.
        # ``header_sd_channel.f90`` L33); a CSV twin is opened in the same
        # block as its ``.txt``, so either name counts.
        return source.name in self._files_out or f"{name}.txt" in self._files_out


class OutputSeries:
    """One daily or monthly output file, queried through a parquet copy.

    Built by :meth:`SeriesAccessor.get` from the header alone. The
    attributes describe the file as it was when opened:

    * ``columns``: canonical columns the header carries, identifiers
      included, in the order of the ``_aa`` column table;
    * ``units``: variable -> unit, for the columns the units line covers;
    * ``unknown_columns``: header columns outside the table (not stored);
    * ``listed_in_files_out``: whether the folder's ``files_out.out``
      lists the file, ``None`` when there is no ``files_out.out``.
    """

    def __init__(
        self,
        path: Path,
        *,
        columns: Sequence[str],
        cache_dir: Path,
        stem: str | None = None,
        listed_in_files_out: bool | None = None,
    ) -> None:
        header = read_output_header(path)
        name_to_idx, header_deduped, unknowns = map_columns_by_name(
            header.header, tuple(columns), path=path, line_no=2
        )
        present = tuple(name for name in _dedupe_columns(tuple(columns)) if name_to_idx[name] >= 0)
        self.path = path
        self.source_kind: Literal["txt", "csv"] = _cache.source_kind(path)
        self.title = header.title
        self.columns: tuple[str, ...] = present
        self.units, self.units_note = _units_by_column(header, header_deduped, present)
        self.unknown_columns: tuple[str, ...] = tuple(name for name, _ in unknowns)
        self.listed_in_files_out = listed_in_files_out
        self._header = header
        self._table = tuple(columns)
        stem = stem or path.stem
        self._parquet = Path(cache_dir) / f"{stem}.parquet"
        self._meta_path = Path(cache_dir) / f"{stem}.meta.json"

    def __repr__(self) -> str:
        return f"OutputSeries({str(self.path)!r}, source_kind={self.source_kind!r})"

    def query(
        self,
        *,
        variables: Sequence[str],
        objects: Sequence[str] | None = None,
        date_range: tuple[date, date] | None = None,
    ) -> pd.DataFrame:
        """Return the requested variables for some objects and / or dates.

        ``variables`` is required, and at least one of ``objects`` (names,
        e.g. ``["cha033", "cha073"]``) and ``date_range`` (inclusive)
        must be given as well: reading the whole file is what this
        reader exists to avoid. Unknown variables or object names raise
        :class:`ValueError` naming them; a mistyped gauge never yields
        an empty frame.

        The result is long format: ``date`` (datetime64), ``name``,
        ``unit``, ``gis_id``, then the variables in the requested order,
        sorted by ``name`` then ``date``. ``df.attrs`` carries
        ``source_path``, ``title`` and ``units`` (of the returned
        variables). :func:`pivot_objects` turns it into one column per
        object.
        """
        wanted = self._check_variables(variables)
        if objects is None and date_range is None:
            raise ValueError("query needs objects or date_range in addition to variables")
        span = None if date_range is None else _check_date_range(date_range)
        meta = self._meta()

        filters: list[tuple[str, str, Any]] = []
        if objects is not None:
            filters.append(("name", "in", self._check_objects(objects, meta)))
        if span is not None:
            filters.extend([("date", ">=", span[0]), ("date", "<=", span[1])])
        df = self._run([*_KEY_COLUMNS, *wanted], filters)
        df["date"] = pd.to_datetime(df["date"])
        df.attrs["source_path"] = str(self.path)
        df.attrs["title"] = self.title
        df.attrs["units"] = {name: self.units[name] for name in wanted if name in self.units}
        return df

    def objects_present(self) -> tuple[str, ...]:
        """Object names in the file, in order of first appearance (``unit`` order)."""
        return self._meta().objects

    def date_span(self) -> tuple[date, date]:
        """First and last date with a row."""
        meta = self._meta()
        return meta.date_min, meta.date_max

    def _check_variables(self, variables: Sequence[str]) -> tuple[str, ...]:
        if isinstance(variables, str):
            raise TypeError("variables must be a sequence of column names, not a string")
        wanted = tuple(variables)
        if not wanted:
            raise ValueError("query needs at least one variable")
        unknown = [name for name in wanted if name not in self.columns]
        if unknown:
            raise ValueError(
                f"unknown variable(s) {unknown} in {self.path.name}; "
                f"available: {', '.join(self.columns)}"
            )
        fixed = [name for name in wanted if name in _KEY_COLUMNS]
        if fixed:
            raise ValueError(f"{fixed} are always returned; ask for other variables")
        if len(set(wanted)) != len(wanted):
            raise ValueError(f"variables repeat a name: {list(wanted)}")
        return wanted

    def _check_objects(self, objects: Sequence[str], meta: _cache.SeriesMeta) -> list[str]:
        if isinstance(objects, str):
            raise TypeError("objects must be a sequence of names, not a string")
        names = list(dict.fromkeys(objects))
        if not names:
            raise ValueError("objects is empty; pass at least one name or leave it out")
        known = set(meta.objects)
        unknown = [name for name in names if name not in known]
        if unknown:
            sample = ", ".join(meta.objects[:5])
            more = ", ..." if len(meta.objects) > 5 else ""
            raise ValueError(
                f"unknown object(s) {unknown} in {self.path.name}; "
                f"it has {len(meta.objects)} objects ({sample}{more})"
            )
        return names

    def _meta(self) -> _cache.SeriesMeta:
        """The cache meta, rebuilding the parquet copy when it is stale or missing."""
        try:
            current = read_output_header(self.path)
        except FileNotFoundError as exc:
            raise OutputParseError(self.path, 0, "file no longer exists") from exc
        if current.header != self._header.header:
            raise OutputParseError(
                self.path, 2, "header changed since this series was opened; read the project again"
            )
        meta = _cache.load_valid_meta(self._meta_path, self._parquet, current)
        if meta is not None:
            return meta
        return _cache.build(
            current, columns=self._table, parquet=self._parquet, meta_path=self._meta_path
        )

    def _run(self, columns: list[str], filters: list[tuple[str, str, Any]]) -> pd.DataFrame:
        """Read the parquet copy; rebuild it once if pyarrow cannot read it."""
        import pyarrow as pa

        try:
            return _read_parquet(self._parquet, columns, filters)
        except (pa.ArrowException, OSError):
            _cache.discard(self._parquet, self._meta_path)
        self._meta()
        try:
            return _read_parquet(self._parquet, columns, filters)
        except (pa.ArrowException, OSError) as exc:
            raise OutputParseError(
                self.path, 0, f"cached copy {self._parquet} cannot be read after a rebuild ({exc})"
            ) from exc


def pivot_objects(df: pd.DataFrame, variable: str) -> pd.DataFrame:
    """One column per object for ``variable`` of a :meth:`OutputSeries.query` result.

    The index is ``date``; columns are object names in sorted order.
    ``attrs`` keeps ``source_path`` and ``title``, and ``units`` keeps
    ``variable`` only.
    """
    if variable in _KEY_COLUMNS or variable not in df.columns:
        values = [c for c in df.columns if c not in _KEY_COLUMNS]
        raise ValueError(f"{variable!r} is not a variable of this frame; it has {values}")
    wide = df.pivot(index="date", columns="name", values=variable)
    wide.columns.name = None
    attrs = dict(df.attrs)
    units = attrs.get("units", {})
    attrs["units"] = {variable: units[variable]} if variable in units else {}
    wide.attrs = attrs
    return wide


def _read_parquet(
    parquet: Path, columns: list[str], filters: list[tuple[str, str, Any]]
) -> pd.DataFrame:
    """Rows of ``parquet`` that pass ``filters``, sorted by ``name`` then ``date``.

    Row groups are time-major, so a name filter cannot skip groups; the
    column projection keeps the scan to the requested columns. Measured
    on URU (``channel_sdmorph_day``, 211 objects x 3653 days), four
    gauges over the full period take about 0.05 s warm.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pq.read_table(parquet, columns=columns, filters=filters).select(columns)
    # ``name`` is stored dictionary-encoded, which sort_by does not accept.
    at = table.schema.get_field_index("name")
    table = table.set_column(at, "name", table.column(at).cast(pa.string()))
    table = table.sort_by([("name", "ascending"), ("date", "ascending")])
    df: pd.DataFrame = table.to_pandas(date_as_object=False)
    return df


def _check_date_range(date_range: tuple[date, date]) -> tuple[date, date]:
    start, end = (_as_date(value) for value in date_range)
    if start > end:
        raise ValueError(f"date_range starts after it ends: {start} > {end}")
    return start, end


def _as_date(value: date) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise TypeError(f"date_range needs datetime.date values, got {type(value).__name__}")


def _units_by_column(
    header: OutputHeader, header_deduped: Sequence[str], columns: Sequence[str]
) -> tuple[dict[str, str], str | None]:
    """Map units to columns (D1); ``({}, reason)`` when the counts do not reconcile."""
    keep = set(columns)
    if header.path.suffix.lower() == ".csv":
        if len(header.units) != len(header.header):
            return {}, (
                f"units line has {len(header.units)} field(s) for "
                f"{len(header.header)} header column(s)"
            )
        pairs = list(zip(header_deduped, header.units, strict=True))
    else:
        # The units line skips the identifiers, the ``null`` spacers and the
        # ``plant_cov`` / ``mgt_ops`` text labels that end the HRU headers.
        physical = [
            name
            for name, raw in zip(header_deduped, header.header, strict=True)
            if raw not in STRICT_CORE
            and raw.lower() != "null"
            and raw not in ("plant_cov", "mgt_ops")
        ]
        if len(header.units) != len(physical):
            return {}, (
                f"units line has {len(header.units)} token(s) for {len(physical)} "
                "physical column(s) that are not 'null'"
            )
        pairs = list(zip(physical, header.units, strict=True))
    return {name: unit for name, unit in pairs if unit and name in keep}, None


def _header_only(path: Path) -> bool:
    """True when ``path`` has its three header lines and no non-blank line after them.

    A file with fewer than three lines is not header-only: it is broken,
    and :meth:`SeriesAccessor.get` reports it.
    """
    with path.open("rb") as fh:
        for _ in range(3):
            if not fh.readline(_MAX_HEADER_LINE_BYTES):
                return False
        while raw := fh.readline(_MAX_HEADER_LINE_BYTES):
            if raw.strip():
                return False
    return True


def _csv_revision(path: Path) -> int:
    """Major SWAT+ revision in a CSV's title line, or 0 when it has none."""
    with path.open("rb") as fh:
        title = fh.readline(_MAX_HEADER_LINE_BYTES).decode("utf-8", errors="replace")
    match = _REVISION_RE.search(title)
    return int(match.group(1)) if match else 0


def _read_files_out(path: Path) -> frozenset[str] | None:
    """File names listed in ``files_out.out`` (last token of each line after the title)."""
    if not path.is_file():
        return None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]
    return frozenset(tokens[-1] for line in lines if (tokens := line.split()))


__all__ = [
    "SERIES_NAMES",
    "OutputSeries",
    "SeriesAccessor",
    "SeriesName",
    "pivot_objects",
    "series_cache_dir",
]
