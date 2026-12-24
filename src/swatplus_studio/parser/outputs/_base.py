"""Shared reader for SWAT+ tabular annual / yearly output files.

SWAT+ output files share a repeating line layout:

* line 1 — free-text title (writer id, run timestamp, model revision);
* line 2 — whitespace-separated column header;
* line 3 — whitespace-separated unit row (shorter than the header — id /
  text columns have no unit, so the units start at the first physical
  variable);
* lines 4+ — whitespace-separated data rows, typically with right-justified
  numbers and left-justified text values.

These files are tabular time-series, not inputs: we return a
:class:`pandas.DataFrame` rather than a pydantic model.

**Header names are ground truth.** The shared reader maps declared
columns to the actual on-disk header *by name*, via
:func:`map_columns_by_name`. The Fortran simulator rev — which is
baked into the compiled binary and can differ from the Editor rev
declared in ``file.cio`` — is free to reorder, rename, or omit
individual physical columns between revisions. As long as the seven
row-identifier columns (``jday``, ``mon``, ``day``, ``yr``, ``unit``,
``gis_id``, ``name``) are present, the parser degrades gracefully:

* canonical columns absent from the header map to ``-1`` and render as
  ``NaN`` / ``None`` in the resulting DataFrame (module was off, or the
  rev never emitted that field);
* ``optional_columns`` absent from the header are simply left out of
  the DataFrame (rev.61.0.1 binaries write no ``plant_cov`` /
  ``mgt_ops`` labels at all);
* header columns the parser doesn't know about become
  :class:`~swatplus_studio.diagnostics.drift.DriftRecord`
  ``category="unknown_column"`` entries — surfaced via the CLI drift
  footer, never raising.

Repeated column names: ``channel_sd_aa`` / ``reservoir_aa`` /
``wetland_aa`` use the literal ``null`` three times as a separator
between the storage, inflow and outflow blocks; ``channel_sdmorph_aa``
repeats ``deg_btm`` and ``deg_bank``. We disambiguate in place by
appending ``_2``, ``_3`` suffixes (on both the canonical list and the
header), so name-based mapping sees unique labels.

**Row widths follow the Fortran writers** (checked against tags
61.0.1, 61.0.2.61 and main, and against real runs):

* HRU, channel, aquifer, reservoir and wetland files: every row has
  exactly one token per header column (``hru_output.f90`` writes
  ``plant_cov`` / ``mgt_ops`` / ``percn`` after the physical fields).
* Basin files (``basin_scope=True``): ``output_landscape_init.f90``
  writes the HRU header types (``wb_hdr``, ``nb_hdr``, ``ls_hdr``,
  ``pw_hdr``), which end with ``plant_cov`` / ``mgt_ops`` (and ``percn``
  for ``ls_hdr``), but ``basin_output.f90`` writes only the basin
  physical fields. Rows stop where those labels begin, so the labels
  come through as ``None``.
* ``basin_wb_aa`` only (``scenario_tail=True``): ``basin_output.f90``
  writes ``bwb_a, cal_sim, cal_adj`` with format 103
  (``4i6,2x,2a,2x,a16,42f12.3,a,f17.3``). ``cal_sim`` is a 29-character
  label (``time_module.f90``: default ``" Original Simulation"``, soft
  calibration sets e.g. ``" first esco adj "``), so it spans one or more
  tokens, and ``cal_adj`` is one number. That block follows the physical
  fields and is not declared in the header; :func:`strip_trailing_scenario_tokens`
  removes it, but only when it is really there.

* Daily and monthly ``channel_sd``, ``channel_sdmorph`` and ``aquifer``
  files (the series of :mod:`~swatplus_studio.parser.outputs.series`): the
  same writers and header types as ``_aa`` at every time step, one token
  per header column, no trailing block (``sd_channel_output.f90`` L33-35 /
  L58-60, ``sd_chanmorph_output.f90`` L20 / L35, ``aquifer_output.f90``
  L22 / L37, identical at 61.0.1, 61.0.2.61 and main).

A row whose width cannot be reconciled with its header raises
:class:`OutputParseError` naming the file and line, instead of padding
or dropping real values. :func:`reconcile_row` holds these rules for the
eager ``_aa`` reader and the series converter alike.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from swatplus_studio.parser._base import (
    Line,
    ParseError,
    parse_nullable_str,
    record_unknown_columns,
)

_TEXT_COLUMNS: frozenset[str] = frozenset({"name", "plant_cov", "mgt_ops"})
# Optional labels: ``hru_output.f90`` writes ``lum(ilu)%plant_cov`` /
# ``lum(ilu)%mgt_ops``, copied from ``landuse.lum``'s ``plnt_com`` / ``mgt``,
# which are the literal ``null`` when the land use has none. As for every
# optional text field of the input parsers, ``null`` becomes a missing value.
_NULLABLE_TEXT_COLUMNS: frozenset[str] = frozenset({"plant_cov", "mgt_ops"})

# A Fortran ``f`` / ``e`` edit-descriptor value (``0.000``, ``-5.091``,
# ``0.1660E+02``); overflow asterisks and words do not match.
_FORTRAN_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][-+]?\d+)?")

STRICT_CORE: tuple[str, ...] = (
    "jday", "mon", "day", "yr", "unit", "gis_id", "name",
)  # fmt: skip
"""The seven row-identifier columns every SWAT+ ``*_aa.txt`` writer emits.

Name-based mapping requires these to be present — without them the file
is unrecognisable as an SWAT+ output and guessing at column semantics
from physical fields alone would be unsafe. A header missing any of
these raises :class:`OutputParseError` rather than degrading silently.
"""


class OutputParseError(ParseError):
    """A SWAT+ output file failed to parse.

    A :class:`~swatplus_studio.parser._base.ParseError`, so it formats as
    ``<path>:<line>: <reason>`` and carries ``line_no``. The outputs
    namespace catches it per file; input-file errors keep propagating.
    """


# A header line is about 1,000 characters (66 columns of 15); the cap only
# stops a file without line breaks from being read whole as "line 1".
_MAX_HEADER_LINE_BYTES = 1 << 20


@dataclass(frozen=True)
class OutputHeader:
    """The three header lines of a SWAT+ output file.

    ``header`` and ``units`` are the raw tokens of lines 2 and 3: split
    on whitespace for a ``.txt``, on commas and stripped for a ``.csv``
    (where blank unit fields are kept, so the units line stays 1:1 with
    the header). Repeated names are not de-duplicated here;
    :func:`map_columns_by_name` does that.
    """

    path: Path
    title: str
    header: tuple[str, ...]
    units: tuple[str, ...]
    first_data_line: int  # 1-based; 4 for both formats


def read_output_header(path: Path) -> OutputHeader:
    """Read the title, header and units lines of ``path``, and nothing more.

    Opens the file in binary mode and calls ``readline()`` three times,
    so a series file of hundreds of MB costs the same as a small one, and
    bytes after line 3 are never decoded. The CSV twins that SWAT+ writes
    with ``print.prt`` ``csvout = y`` carry the same three lines,
    comma-separated (``header_sd_channel.f90`` L42-44 at main).

    Raises :class:`OutputParseError` when the file has fewer than three
    lines (line 0) or a header line is not UTF-8 (that line's number).
    """
    is_csv = path.suffix.lower() == ".csv"
    lines: list[str] = []
    with path.open("rb") as fh:
        for line_no in range(1, 4):
            raw = fh.readline(_MAX_HEADER_LINE_BYTES)
            if not raw:
                raise OutputParseError(
                    path,
                    0,
                    f"file has {len(lines)} line(s); expected at least 3 (title + header + units)",
                )
            if len(raw) == _MAX_HEADER_LINE_BYTES and not raw.endswith(b"\n"):
                raise OutputParseError(
                    path, line_no, f"line is longer than {_MAX_HEADER_LINE_BYTES} bytes"
                )
            try:
                lines.append(raw.decode("utf-8").rstrip("\r\n"))
            except UnicodeDecodeError as exc:
                raise OutputParseError(path, line_no, f"not UTF-8 text ({exc.reason})") from exc
    title, header_line, units_line = lines
    if is_csv:
        header = tuple(tok.strip() for tok in header_line.split(","))
        units = tuple(tok.strip() for tok in units_line.split(","))
    else:
        header = tuple(header_line.split())
        units = tuple(units_line.split())
    return OutputHeader(
        path=path,
        title=title.rstrip(),
        header=header,
        units=units,
        first_data_line=4,
    )


def _expected_widths(header_width: int, data_width: int, scenario_tail: bool) -> str:
    widths = " or ".join(str(w) for w in sorted({header_width, data_width}, reverse=True))
    expected = f"expected {widths} for a {header_width}-column header"
    if scenario_tail:
        expected += " (plus the cal_sim / cal_adj block)"
    return expected


def reconcile_row(
    tokens: Sequence[str],
    *,
    header_width: int,
    data_width: int,
    scenario_tail: bool,
    path: Path,
    line_no: int,
) -> Sequence[str | None]:
    """Return one data row as exactly ``header_width`` values, or raise.

    The width rules of the module docstring, in one place for the eager
    ``_aa`` reader and the series converter:

    * ``scenario_tail`` (``basin_wb_aa``) first strips the ``cal_sim`` /
      ``cal_adj`` block when it is really there;
    * a row of ``header_width`` tokens is returned unchanged;
    * a row of ``data_width`` tokens (basin scope, where the trailing
      optional labels of the shared HRU header carry no values) is
      padded with ``None`` for those labels;
    * any other width raises :class:`OutputParseError` with ``path`` and
      ``line_no``; values are never padded or dropped otherwise.

    Channel and aquifer files, daily to average annual, pass
    ``data_width == header_width`` and no tail: one token per column.
    """
    raw_width = len(tokens)
    if scenario_tail:
        tokens = strip_trailing_scenario_tokens(tokens, data_width)[0]
    if len(tokens) == header_width:
        return tokens
    if len(tokens) == data_width:
        return [*tokens, *([None] * (header_width - data_width))]
    raise OutputParseError(
        path,
        line_no,
        f"row has {raw_width} token(s); {_expected_widths(header_width, data_width, scenario_tail)}",
    )


def strip_trailing_scenario_tokens(
    tokens: Sequence[str],
    data_width: int,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Split ``basin_wb_aa``'s ``cal_sim`` / ``cal_adj`` block off a data row.

    ``data_width`` is the number of tokens the writer fills from the
    header (identifiers plus physical fields). The block is detected
    when the tokens after ``data_width`` are one or more label words
    (none of them numeric) followed by exactly one number. Returns
    ``(declared, trailing)``; when no block is detected the row comes
    back unchanged with an empty ``trailing`` tuple, and the caller's
    width check decides whether the row is valid.
    """
    tail = tuple(tokens[data_width:])
    if len(tail) < 2:
        return tuple(tokens), ()
    *label, value = tail
    if not _FORTRAN_NUMBER_RE.fullmatch(value) or any(
        _FORTRAN_NUMBER_RE.fullmatch(tok) for tok in label
    ):
        return tuple(tokens), ()
    return tuple(tokens[:data_width]), tail


def map_columns_by_name(
    header_tokens: Sequence[str],
    canonical_fields: Sequence[str],
    *,
    path: Path,
    line_no: int,
    strict_core: Sequence[str] = STRICT_CORE,
) -> tuple[dict[str, int], tuple[str, ...], tuple[tuple[str, int], ...]]:
    """Build a name→header-position map from the actual on-disk header.

    The canonical list declares every column the parser knows how to
    emit into the DataFrame. The actual file header declares what the
    Fortran simulator rev wrote. The two need not match in order, in
    count, or in the exact set of names; this function reconciles them
    by name.

    Returns ``(name_to_idx, header_deduped, unknown_columns)``:

    * ``name_to_idx`` — each canonical name (after duplicate-name
      deduplication via :func:`_dedupe_columns`) mapped to its
      0-based position in the deduplicated header, or ``-1`` if the
      header doesn't emit that column.
    * ``header_deduped`` — the on-disk header with repeated names
      suffixed (``null`` → ``null_2`` → ``null_3``). Downstream data-row
      parsing uses this width as the authoritative column count.
    * ``unknown_columns`` — ``(name, position)`` pairs for each header
      token whose deduplicated name is absent from ``canonical_fields``,
      in header order. Callers emit a
      :class:`~swatplus_studio.diagnostics.drift.DriftRecord` with
      ``category="unknown_column"`` per entry.

    Contract:

    * **Order-agnostic.** The ordering of ``canonical_fields`` does not
      constrain the header; only the set of declared names matters.
    * **strict_core must be present.** Every name in ``strict_core``
      must appear in ``header_tokens`` — missing identifiers are a
      file-recognition failure, not drift, so we raise. Defaults to the
      seven ``*_aa.txt`` row identifiers (:data:`STRICT_CORE`).
    * **Ambiguous duplicates raise.** A header that repeats a canonical
      name more times than canonical itself declares is ambiguous and
      raises :class:`OutputParseError` — e.g. a writer emitting
      ``nuptake`` twice when the schema expects it once. Legitimate
      canonical duplicates (``null`` x 3 in channel / reservoir / wetland
      schemas) match via the dedup machinery without raising.
    """
    header_count = Counter(header_tokens)
    canonical_count = Counter(canonical_fields)

    missing_core = [name for name in strict_core if name not in header_count]
    if missing_core:
        raise OutputParseError(
            path,
            line_no,
            f"missing required core column(s) {missing_core} in header {list(header_tokens)}",
        )

    for name, count in header_count.items():
        expected = canonical_count.get(name, 0)
        if expected > 0 and count > expected:
            raise OutputParseError(
                path,
                line_no,
                f"header contains {count} occurrence(s) of {name!r} but "
                f"canonical schema expects {expected}; ambiguous",
            )

    header_deduped = _dedupe_columns(tuple(header_tokens))
    canonical_deduped = _dedupe_columns(tuple(canonical_fields))
    header_positions = {name: i for i, name in enumerate(header_deduped)}

    name_to_idx = {name: header_positions.get(name, -1) for name in canonical_deduped}

    canonical_set = set(canonical_deduped)
    unknown_columns = tuple(
        (name, i) for i, name in enumerate(header_deduped) if name not in canonical_set
    )

    return name_to_idx, header_deduped, unknown_columns


def read_aa_output(
    path: Path,
    *,
    columns: tuple[str, ...],
    optional_columns: tuple[str, ...] = (),
    basin_scope: bool = False,
    scenario_tail: bool = False,
) -> pd.DataFrame:
    """Read a SWAT+ annual / yearly tabular output file into a DataFrame.

    ``columns`` always appear in the DataFrame (``NaN`` / ``None`` when
    the header lacks one). ``optional_columns`` appear only when the
    header carries them, and their absence is not drift. Header tokens
    in neither list are recorded as ``unknown_column`` drift. Matching
    is by name, so reordered headers parse fine.

    ``basin_scope`` marks the basin files, whose rows stop before the
    trailing optional labels of the shared HRU header; ``scenario_tail``
    marks ``basin_wb_aa``, whose rows end with the ``cal_sim`` /
    ``cal_adj`` block. See the module docstring for the Fortran sources.

    The title and unit row travel on ``df.attrs`` so downstream code can
    reference them without re-opening the file:

    * ``df.attrs["title"]`` — raw first line as written by SWAT+.
    * ``df.attrs["units"]`` — tuple of unit tokens, in the order they
      appear in the unit row (shorter than the column list — see module
      docstring).
    * ``df.attrs["source_path"]`` — original file path as a string.
    """
    title, header_tokens, units, data_lines, line_offset = _read_preamble(path)

    name_to_idx, header_deduped, unknowns = map_columns_by_name(
        header_tokens,
        columns + optional_columns,
        path=path,
        line_no=2,
    )
    first_row = next(
        (
            Line(line_no=line_offset + i, text=raw.rstrip(), tokens=tuple(raw.split()))
            for i, raw in enumerate(data_lines)
            if raw.strip()
        ),
        None,
    )
    record_unknown_columns(unknowns, first_row, file=path.name)

    data_width = len(header_deduped)
    if basin_scope:
        optional = set(optional_columns)
        while data_width > 0 and header_deduped[data_width - 1] in optional:
            data_width -= 1

    optional_present = tuple(name for name in optional_columns if name_to_idx.get(name, -1) >= 0)
    df_columns = _dedupe_columns(columns) + optional_present

    return _build_dataframe(
        path=path,
        title=title,
        units=units,
        df_columns=df_columns,
        header_deduped=header_deduped,
        name_to_idx=name_to_idx,
        data_width=data_width,
        scenario_tail=scenario_tail,
        data_lines=data_lines,
        line_offset=line_offset,
    )


def _read_preamble(
    path: Path,
) -> tuple[str, tuple[str, ...], tuple[str, ...], list[str], int]:
    """Split the title / header / units / data-lines of a SWAT+ output file."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise OutputParseError(path, 0, f"not UTF-8 text ({exc.reason})") from exc
    if len(lines) < 3:
        raise OutputParseError(
            path,
            0,
            f"file has {len(lines)} line(s); expected at least 3 (title + header + units)",
        )
    title = lines[0].rstrip()
    header_tokens = tuple(lines[1].split())
    units = tuple(lines[2].split())
    return title, header_tokens, units, lines[3:], 4


def _build_dataframe(
    *,
    path: Path,
    title: str,
    units: tuple[str, ...],
    df_columns: tuple[str, ...],
    header_deduped: tuple[str, ...],
    name_to_idx: dict[str, int],
    data_width: int,
    scenario_tail: bool,
    data_lines: list[str],
    line_offset: int,
) -> pd.DataFrame:
    """Row parsing + DataFrame construction.

    ``df_columns`` drives the resulting DataFrame shape — each row is
    built by looking up each canonical name in ``name_to_idx`` and
    pulling the corresponding on-disk token. Canonical names whose
    ``name_to_idx`` entry is ``-1`` (not emitted by this writer rev)
    render as ``None`` / ``NaN``. Row widths go through
    :func:`reconcile_row`: one token per header column, or exactly
    ``data_width`` tokens (basin scope: the trailing optional labels are
    then ``None``), after the scenario block is removed when
    ``scenario_tail`` is set.
    """
    header_width = len(header_deduped)

    rows: list[list[str | None]] = []
    for offset, raw in enumerate(data_lines):
        if not raw.strip():
            continue
        header_row = reconcile_row(
            raw.split(),
            header_width=header_width,
            data_width=data_width,
            scenario_tail=scenario_tail,
            path=path,
            line_no=line_offset + offset,
        )

        row: list[str | None] = []
        for name in df_columns:
            value = header_row[name_to_idx[name]] if name_to_idx[name] >= 0 else None
            if value is not None and name in _NULLABLE_TEXT_COLUMNS:
                value = parse_nullable_str(value)
            row.append(value)
        rows.append(row)

    df = pd.DataFrame(rows, columns=list(df_columns))

    for col in df_columns:
        if col in _TEXT_COLUMNS:
            continue
        # Stripped of any ``_N`` dedup suffix: a repeated physical column
        # (``deg_btm_2``) is still numeric, but a repeated text identifier
        # wouldn't appear in _TEXT_COLUMNS anyway, so this is defensive.
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df.attrs["title"] = title
    df.attrs["units"] = units
    df.attrs["source_path"] = str(path)
    return df


def _dedupe_columns(columns: tuple[str, ...]) -> tuple[str, ...]:
    """Append ``_2``, ``_3`` suffixes to repeated names, preserving order."""
    counts: dict[str, int] = {}
    result: list[str] = []
    for name in columns:
        counts[name] = counts.get(name, 0) + 1
        result.append(name if counts[name] == 1 else f"{name}_{counts[name]}")
    return tuple(result)
