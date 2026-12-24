"""Convert one SWAT+ daily / monthly output file to parquet, in bounded batches.

The ``.txt`` outputs separate values with runs of blanks (left-justified
text, right-justified numbers), so a CSV reader, which wants a
one-character delimiter, cannot read them, and the width rules of
:mod:`swatplus_studio.parser.outputs._base` would have to be restated in
its options. The file is therefore tokenized once, in Python, and written to
parquet; queries then run on the parquet.

Per batch of about :data:`BATCH_TOKENS` tokens:

1. each non-blank line is split (on whitespace for a ``.txt``, on commas
   with the padding stripped for a ``.csv``) and its width checked by
   :func:`~swatplus_studio.parser.outputs._base.reconcile_row`, so every
   width error names its file and line;
2. the checked tokens are re-joined with commas and pyarrow's CSV parser
   types the whole batch in C++ (on URU this is about three times faster
   than building one Arrow array per column from Python strings). A
   token that is not a number (Fortran overflow asterisks, an ``E``
   field with a three-digit exponent such as ``.123457+100``) sends that
   batch through a slower per-column path where it becomes null and is
   counted;
3. ``date`` is built from the row's own ``yr``, ``mon`` and ``day``
   (V6: ``time_control.f90`` / ``xmon.f90``; monthly rows are written on
   the month's last day, Feb 29 in leap years), and a name repeated
   within one date raises;
4. the batch is appended to the parquet file through
   ``pyarrow.parquet.ParquetWriter``, so memory stays bounded whatever
   the file size.

Types: ``jday``, ``mon``, ``day``, ``yr``, ``unit``, ``gis_id`` int32;
``name`` dictionary-encoded string; physical columns float64; ``date``
date32. Columns of the canonical table the header lacks are written as
nulls, so every file of one kind has the same parquet schema; header
columns outside the table are not stored.

pyarrow's CSV and parquet modules are imported inside the functions that
use them: ``check`` imports this package but never converts a series.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from swatplus_studio.parser.outputs._base import (
    OutputHeader,
    OutputParseError,
    _dedupe_columns,
    map_columns_by_name,
    reconcile_row,
)

if TYPE_CHECKING:
    import pyarrow as pa

BATCH_TOKENS: Final = 50_000 * 33
"""Tokens per batch (one parquet row group): 50,000 rows of a 33-column file.

Measured on URU ``channel_sdmorph_day.txt`` (347 MB, 770,783 rows):
conversion time is flat between 20,000 and 100,000 rows per batch, while
peak memory grows with rows times width (about 80, 150 and 220 MiB above
the interpreter for 20,000, 50,000 and 100,000 rows). Counting tokens
rather than rows keeps the 66-column ``channel_sd`` files at the same
memory as ``channel_sdmorph``.
"""

INT_COLUMNS: Final = frozenset({"jday", "mon", "day", "yr", "unit", "gis_id"})
TEXT_COLUMNS: Final = frozenset({"name"})
# Labels that end the header the basin and landscape-unit files share with
# the HRU files (``output_landscape_init.f90``): their rows stop before them.
_TRAILING_LABELS: Final = frozenset({"plant_cov", "mgt_ops", "percn"})


@dataclass(frozen=True)
class Conversion:
    """What one conversion found, recorded in the cache meta."""

    rows: int
    non_numeric_tokens: int
    objects: tuple[str, ...]  # in order of first appearance (``unit`` order)
    date_min: date
    date_max: date


def output_schema(columns: Sequence[str]) -> pa.Schema:
    """Parquet schema for a canonical column table: ``date`` first, then the table."""
    import pyarrow as pa

    fields = [pa.field("date", pa.date32())]
    for name in _dedupe_columns(tuple(columns)):
        fields.append(pa.field(name, _arrow_type(name)))
    return pa.schema(fields)


def convert_to_parquet(
    header: OutputHeader,
    *,
    columns: Sequence[str],
    dest: Path,
    batch_rows: int | None = None,
) -> Conversion:
    """Convert the file ``header`` was read from into a parquet file at ``dest``.

    ``columns`` is the canonical table of the file's kind (e.g.
    :data:`~swatplus_studio.parser.outputs.channel_sdmorph_aa.COLUMNS`);
    the header is mapped onto it by name. ``dest`` is written directly:
    the cache writes to a temporary name and renames it afterwards.
    ``batch_rows`` defaults to :data:`BATCH_TOKENS` divided by the width.

    Raises :class:`OutputParseError` (``<path>:<line>: <reason>``) for a
    bad row width, an impossible date, a name repeated within one date,
    text that is not UTF-8, or a file without data rows.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = header.path
    name_to_idx, header_deduped, _ = map_columns_by_name(
        header.header, tuple(columns), path=path, line_no=2
    )
    canonical = _dedupe_columns(tuple(columns))
    present = [name for name in canonical if name_to_idx[name] >= 0]
    schema = output_schema(columns)
    parser = _BatchParser(path, header_deduped=header_deduped, present=present)
    width = len(header_deduped)
    data_width = width
    while data_width > 0 and header_deduped[data_width - 1] in _TRAILING_LABELS:
        data_width -= 1
    if batch_rows is None:
        batch_rows = max(1, BATCH_TOKENS // width)

    rows = 0
    non_numeric = 0
    objects: dict[str, None] = {}
    guard = _DuplicateNameGuard(path)
    date_min: date | None = None
    date_max: date | None = None
    with pq.ParquetWriter(dest, schema) as writer:
        for lines, line_nos in _batches(
            header, width=width, data_width=data_width, batch_rows=batch_rows
        ):
            table, bad = parser.parse(lines, line_nos)
            non_numeric += bad
            days = _dates(table, path=path, line_nos=line_nos)
            names = table.column("name").to_pylist()
            guard.check(days, names, line_nos)
            objects.update(dict.fromkeys(names))

            n = table.num_rows
            arrays: list[Any] = [pa.array(days, pa.date32())]
            for name in canonical:
                if name_to_idx[name] < 0:
                    arrays.append(pa.nulls(n, _arrow_type(name)))
                elif name in TEXT_COLUMNS:
                    arrays.append(table.column(name).combine_chunks().dictionary_encode())
                else:
                    arrays.append(table.column(name))
            writer.write_table(pa.Table.from_arrays(arrays, schema=schema))

            rows += n
            first, last = _to_date(days.min()), _to_date(days.max())
            date_min = first if date_min is None else min(date_min, first)
            date_max = last if date_max is None else max(date_max, last)

    if date_min is None or date_max is None:
        raise OutputParseError(path, 0, "no data rows after the three header lines")
    return Conversion(
        rows=rows,
        non_numeric_tokens=non_numeric,
        objects=tuple(objects),
        date_min=date_min,
        date_max=date_max,
    )


def _arrow_type(name: str) -> pa.DataType:
    import pyarrow as pa

    if name in INT_COLUMNS:
        return pa.int32()
    if name in TEXT_COLUMNS:
        return pa.dictionary(pa.int32(), pa.string())
    return pa.float64()


def _split_csv(raw: str) -> list[str]:
    # V5: comma delimiter, no quoting, fields padded to their declared
    # width (``name`` keeps its 16 characters); CRLF ends lines.
    return [tok.strip() for tok in raw.split(",")]


def _batches(
    header: OutputHeader, *, width: int, data_width: int, batch_rows: int
) -> Iterator[tuple[list[str], list[int]]]:
    """Yield ``(comma-joined rows, their line numbers)``, ``batch_rows`` at a time.

    Blank lines are skipped. Every row goes through :func:`reconcile_row`:
    one token per header column, as the channel, aquifer, reservoir and
    HRU writers emit at every time step (V1, ``sd_channel_output.f90``
    format 100 ``(4i6,2i8,2x,a,73e15.4)``, ``sd_chanmorph_output.f90``
    ``(4i6,2i8,2x,a,61e15.4)``, ``aquifer_output.f90``
    ``(4i6,2i8,2x,a,20f15.3)``), or ``data_width`` tokens for the basin and
    landscape-unit files, whose rows stop before the trailing
    ``plant_cov`` / ``mgt_ops`` / ``percn`` labels (left empty).
    """
    path = header.path
    is_csv = path.suffix.lower() == ".csv"
    lines: list[str] = []
    line_nos: list[int] = []
    line_no = header.first_data_line - 1
    with path.open(encoding="utf-8") as fh:
        for _ in range(line_no):
            fh.readline()
        try:
            for raw in fh:
                line_no += 1
                if is_csv:
                    if not raw.strip():
                        continue
                    tokens = _split_csv(raw)
                else:
                    tokens = raw.split()
                    if not tokens:
                        continue
                row = reconcile_row(
                    tokens,
                    header_width=width,
                    data_width=data_width,
                    scenario_tail=False,
                    path=path,
                    line_no=line_no,
                )
                lines.append(",".join("" if value is None else value for value in row))
                line_nos.append(line_no)
                if len(lines) >= batch_rows:
                    yield lines, line_nos
                    lines, line_nos = [], []
        except UnicodeDecodeError as exc:
            # Text is decoded in blocks, so the bad byte lies somewhere
            # after the last line read, not necessarily on the next one.
            raise OutputParseError(
                path, line_no, f"not UTF-8 text after this line ({exc.reason})"
            ) from exc
    if lines:
        yield lines, line_nos


class _BatchParser:
    """Types one batch of comma-joined rows with pyarrow's CSV parser."""

    def __init__(self, path: Path, *, header_deduped: Sequence[str], present: Sequence[str]):
        import pyarrow as pa
        import pyarrow.csv as pacsv

        self._path = path
        self._present = list(present)
        self._read = pacsv.ReadOptions(column_names=list(header_deduped))
        self._parse = pacsv.ParseOptions(delimiter=",", quote_char=False, double_quote=False)
        # ``null_values=[]``: Arrow's defaults would turn ``NaN`` / ``null`` /
        # ``N/A`` into nulls silently; here every token is a number or is
        # counted as non-numeric.
        self._typed = pacsv.ConvertOptions(
            column_types={name: _parse_type(name) for name in self._present},
            include_columns=self._present,
            null_values=[],
            strings_can_be_null=False,
        )
        self._strings = pacsv.ConvertOptions(
            column_types={name: pa.string() for name in self._present},
            include_columns=self._present,
            null_values=[],
            strings_can_be_null=False,
        )

    def parse(self, lines: list[str], line_nos: list[int]) -> tuple[pa.Table, int]:
        """Return ``(typed table, non-numeric token count)`` for one batch."""
        import pyarrow as pa
        import pyarrow.csv as pacsv

        payload = "\n".join(lines).encode("utf-8")
        try:
            typed = pacsv.read_csv(
                pa.BufferReader(payload),
                read_options=self._read,
                parse_options=self._parse,
                convert_options=self._typed,
            )
            return typed, 0
        except pa.ArrowInvalid:
            pass
        try:
            table = pacsv.read_csv(
                pa.BufferReader(payload),
                read_options=self._read,
                parse_options=self._parse,
                convert_options=self._strings,
            )
        except pa.ArrowInvalid as exc:
            raise OutputParseError(
                self._path, line_nos[0], f"rows on lines {line_nos[0]}-{line_nos[-1]}: {exc}"
            ) from exc
        bad = 0
        columns: list[Any] = []
        for name in self._present:
            column, n_bad = _coerce(table.column(name), _parse_type(name))
            columns.append(column)
            bad += n_bad
        return pa.Table.from_arrays(columns, names=self._present), bad


def _parse_type(name: str) -> pa.DataType:
    import pyarrow as pa

    return pa.string() if name in TEXT_COLUMNS else _arrow_type(name)


def _coerce(column: pa.ChunkedArray, kind: pa.DataType) -> tuple[pa.Array, int]:
    """Cast a string column to ``kind``; tokens that do not parse become null."""
    import pyarrow as pa

    if pa.types.is_string(kind):
        return column, 0
    try:
        return column.cast(kind), 0
    except pa.ArrowInvalid:
        pass
    parse = int if pa.types.is_integer(kind) else float
    values: list[int | float | None] = []
    bad = 0
    for token in column.to_pylist():
        try:
            values.append(parse(token))
        except ValueError:
            values.append(None)
            bad += 1
    return pa.array(values, kind), bad


def _dates(table: pa.Table, *, path: Path, line_nos: list[int]) -> np.ndarray[Any, Any]:
    """``datetime64[D]`` dates from the ``yr``, ``mon``, ``day`` of each row."""
    parts: list[np.ndarray[Any, Any]] = []
    for name in ("yr", "mon", "day"):
        column = table.column(name)
        if column.null_count:
            i = int(np.flatnonzero(column.is_null().to_numpy())[0])
            raise OutputParseError(path, line_nos[i], f"{name!r} is not an integer")
        parts.append(column.to_numpy().astype(np.int64))
    yr, mon, day = parts
    month = ((yr - 1970) * 12 + (mon - 1)).astype("datetime64[M]")
    days: np.ndarray[Any, Any] = month.astype("datetime64[D]") + (day - 1).astype("timedelta64[D]")
    month_end = (month + 1).astype("datetime64[D]")
    invalid = (mon < 1) | (mon > 12) | (day < 1) | (days >= month_end)
    if invalid.any():
        i = int(np.flatnonzero(invalid)[0])
        raise OutputParseError(
            path, line_nos[i], f"no such date: yr={yr[i]}, mon={mon[i]}, day={day[i]}"
        )
    return days


class _DuplicateNameGuard:
    """Raises when one object name appears twice within one date.

    Each file holds one object type and the writers print one row per
    object per date, in ``unit`` order (V2: the loops of ``command.f90``),
    so the rows of one date are contiguous and their names unique. The
    current date's names carry over from one batch to the next.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._day: int | None = None
        self._names: set[str] = set()

    def check(self, days: np.ndarray[Any, Any], names: list[str], line_nos: list[int]) -> None:
        current, seen = self._day, self._names
        for i, (day, name) in enumerate(zip(days.astype(np.int64).tolist(), names, strict=True)):
            if day != current:
                current, seen = day, set()
            elif name in seen:
                raise OutputParseError(
                    self._path,
                    line_nos[i],
                    f"object {name!r} appears twice on {_to_date(days[i]).isoformat()}",
                )
            seen.add(name)
        self._day, self._names = current, seen


def _to_date(value: Any) -> date:
    return date.fromisoformat(str(np.datetime64(value, "D")))
