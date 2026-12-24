"""Shared parsing helpers for SWAT+ TxtInOut files.

SWAT+ input files are line-oriented plain text. The first line is always a
free-text title written by the tool that produced the file. Subsequent lines
alternate between whitespace-separated column headers and matching value
rows. Some files (like print.prt) contain several header/value sections in
one file.

This module provides the minimal set of utilities every per-file parser
needs: reading lines with their original 1-based numbers preserved,
validating headers, and raising a consistent ParseError so errors surface
to the user as ``<path>:<line>: <reason>``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import pandas as pd
from pydantic import BaseModel, ValidationError

from swatplus_studio import telemetry
from swatplus_studio.diagnostics.drift import DriftRecord, record_drift

_ModelT = TypeVar("_ModelT", bound=BaseModel)
_ResultT = TypeVar("_ResultT")


class ParseError(ValueError):
    """A SWAT+ file failed to parse.

    Raised for input files directly; output files raise the
    :class:`~swatplus_studio.parser.outputs._base.OutputParseError` subclass
    so callers can tolerate a broken output without hiding input errors.
    """

    def __init__(self, path: Path, line_no: int, reason: str) -> None:
        self.path = path
        self.line_no = line_no
        self.reason = reason
        loc = f"{path}:{line_no}" if line_no > 0 else str(path)
        super().__init__(f"{loc}: {reason}")


class UnsupportedSwatPlusVersionError(RuntimeError):
    """Project declares a SWAT+ version older than the supported floor.

    Raised by :func:`swatplus_studio.parser.inputs.file_cio.check_swatplus_version`
    so the CLI and UI callers can catch this separately from a mid-parse
    structural error.
    """


@dataclass(frozen=True)
class Line:
    """A non-empty line with its original 1-based line number and tokens."""

    line_no: int
    text: str
    tokens: tuple[str, ...]


class LineReader:
    """Sequential reader over the non-empty lines of a SWAT+ file.

    Blank lines carry no grammatical meaning in SWAT+ files, so we discard
    them — but we preserve original line numbers so error messages can
    still point at the right line in the user's actual file on disk.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        lines: list[Line] = []
        for i, raw in enumerate(_decode_input(path).splitlines(), start=1):
            stripped = raw.rstrip()
            tokens = stripped.split()
            if tokens:
                lines.append(Line(line_no=i, text=stripped, tokens=tuple(tokens)))
        self._lines = lines
        self._pos = 0

    def eof(self) -> bool:
        return self._pos >= len(self._lines)

    def next(self) -> Line:
        if self._pos >= len(self._lines):
            raise ParseError(self.path, -1, "unexpected end of file")
        line = self._lines[self._pos]
        self._pos += 1
        return line

    def peek(self) -> Line | None:
        """The next line without consuming it, or None at the end of the file."""
        return self._lines[self._pos] if self._pos < len(self._lines) else None

    def remaining(self) -> tuple[Line, ...]:
        """The lines not read yet, without consuming them."""
        return tuple(self._lines[self._pos :])


# SWAT+ opens its inputs without an ``ENCODING=`` specifier
# (``open (107,file=in_basin%codes_bas)`` in basin_read_cc.f90, and the
# same in every other reader), so the Fortran runtime reads raw bytes.
_ENCODING_SOURCE_REF = (
    "https://github.com/swat-model/swatplus/blob/62.0.1/src/basin_read_cc.f90#L19"
)


def _decode_input(path: Path) -> str:
    """Read an input file as UTF-8, falling back to Windows cp1252.

    The SWAT+ Editor writes UTF-8, but a file saved by a Windows tool
    (Notepad, Excel) with accented names is cp1252. SWAT+ itself never
    decodes text, so such a file is valid input: it is decoded as
    cp1252 and a ``spec_compliant`` drift records the fallback. Bytes
    that are neither UTF-8 nor cp1252 raise :class:`ParseError`.
    """
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        utf8_error = exc
    line_no = data.count(b"\n", 0, utf8_error.start) + 1
    try:
        text = data.decode("cp1252")
    except UnicodeDecodeError as exc:
        raise ParseError(path, line_no, f"not UTF-8 or cp1252 text ({utf8_error.reason})") from exc
    record_drift(
        DriftRecord(
            file=path.name,
            column="<encoding>",
            observed=f"cp1252 (first non-UTF-8 byte on line {line_no})",
            expected_by_fortran="raw bytes; SWAT+ does not decode input text",
            category="spec_compliant",
            source_ref=_ENCODING_SOURCE_REF,
        )
    )
    return text


def expect_tokens(line: Line, expected: tuple[str, ...], *, path: Path) -> None:
    """Verify a header line matches the expected column names exactly.

    Comparison is case-insensitive because different SWAT+ writers vary the
    casing, but order and set of names must match. A mismatch almost always
    means a SWAT+ version we haven't taught this parser about, so we fail
    loud rather than silently mis-mapping values to fields.
    """
    got = tuple(tok.lower() for tok in line.tokens)
    want = tuple(tok.lower() for tok in expected)
    if got != want:
        raise ParseError(
            path,
            line.line_no,
            f"expected header of {len(expected)} columns, got {len(line.tokens)}; "
            + _header_differences(line.tokens, expected),
        )


# Header differences named in an ``expect_tokens`` error; the rest are counted.
_MAX_HEADER_DIFFERENCES = 3


def _header_differences(got: tuple[str, ...], expected: tuple[str, ...]) -> str:
    """``column N: expected 'x', got 'y'`` for the first positions that differ."""
    differences = []
    for i in range(max(len(got), len(expected))):
        want = expected[i] if i < len(expected) else None
        have = got[i] if i < len(got) else None
        if (want or "").lower() != (have or "").lower():
            differences.append(
                f"column {i + 1}: expected {'nothing' if want is None else repr(want)}, "
                f"got {'nothing' if have is None else repr(have)}"
            )
    text = "; ".join(differences[:_MAX_HEADER_DIFFERENCES])
    hidden = len(differences) - _MAX_HEADER_DIFFERENCES
    return text + (f" (+{hidden} more)" if hidden > 0 else "")


TRAILING_TEXT = "description"
"""The free-text column that takes every remaining token of a row."""


def expect_header_permissive(
    line: Line,
    expected: Sequence[str],
    *,
    path: Path,
    aliases: Mapping[str, Sequence[str]] | None = None,
    optional: Collection[str] = (),
    trailing: str | None = TRAILING_TEXT,
) -> tuple[dict[str, int], tuple[tuple[str, int], ...]]:
    """Validate expected column names are present; extra columns allowed.

    Returns ``(idx_map, unknown_columns)``:

    - ``idx_map`` maps each expected column name (as spelled in
      ``expected``) to its 0-based position in the actual header.
      Matching is case-insensitive, so downstream lookups stay stable
      regardless of the writer's casing. An ``optional`` name the
      header lacks is absent from the map.
    - ``unknown_columns`` is ``((name, position), ...)`` for every
      header token not matched by any expected name or alias, in
      header order. Callers record a :class:`DriftRecord` with
      ``category="unknown_column"`` per entry.

    ``aliases`` maps an expected name to other labels writers use for
    the same column (SWAT+ Toolbox labels ``codes.bsn`` slot 6
    ``rtu_wq`` where the Editor writes ``swift_out``); a match is
    reported under the expected name.

    Raises :class:`ParseError` if a required (not ``optional``) column
    is absent: missing columns are schema breakage, not drift. When
    ``trailing`` names an expected column (``description`` by default),
    it must also be the last header column, because row parsers give it
    every token from its position to the end of the row: a column after
    it would be swallowed into the free text.

    Unlike :func:`expect_tokens`, order and count are not enforced — a
    permissive parser tolerates superset headers and records the
    divergence rather than failing the whole parse. Use this for files
    where the SWAT+ Editor has evolved its column set faster than our
    baseline (e.g. ``pesticide.pes`` gaining ``pl_uptake``, then
    ``harvest_sink`` and ``resistance_n`` in SWAT+ 62).
    """
    canonical_for: dict[str, str] = {name.lower(): name for name in expected}
    for name, labels in (aliases or {}).items():
        for label in labels:
            canonical_for.setdefault(label.lower(), name)

    idx_map: dict[str, int] = {}
    unknowns: list[tuple[str, int]] = []
    for pos, tok in enumerate(line.tokens):
        key = tok.lower()
        canonical = canonical_for.get(key)
        if canonical is None:
            unknowns.append((tok, pos))
        elif canonical not in idx_map:
            idx_map[canonical] = pos

    missing = [name for name in expected if name not in idx_map and name not in optional]
    if missing:
        raise ParseError(
            path,
            line.line_no,
            f"missing expected column(s) {missing} in header {list(line.tokens)}",
        )
    if trailing is not None and trailing in idx_map:
        after = line.tokens[idx_map[trailing] + 1 :]
        if after:
            raise ParseError(
                path,
                line.line_no,
                f"column {trailing!r} must be the last header column (it takes the rest "
                f"of each row as free text), but {list(after)} follow it",
            )
    return idx_map, tuple(unknowns)


def parse_trailing_text(
    line: Line,
    start: int,
    *,
    path: Path,
    field: str = TRAILING_TEXT,
) -> str | None:
    """Join the tokens of ``line`` from ``start`` on into one free-text value.

    Used for the last-column ``description`` of "name + values +
    description" tables. Every column before ``start`` is required, so a
    shorter row raises :class:`ParseError`. An empty tail, or the literal
    ``null`` SWAT+ writers put in empty text fields, gives ``None``.
    """
    if len(line.tokens) < start:
        raise ParseError(
            path,
            line.line_no,
            f"expected at least {start} tokens before {field!r}, got {len(line.tokens)}",
        )
    text = " ".join(line.tokens[start:])
    return parse_nullable_str(text) if text else None


def read_record(
    reader: LineReader,
    expected: Sequence[str],
    *,
    path: Path,
    file: str,
    aliases: Mapping[str, Sequence[str]] | None = None,
    optional: Collection[str] = (),
) -> tuple[dict[str, str], Line]:
    """Read one header row and its single value row from a control file.

    SWAT+ reads the value row of single-record control files
    (``codes.bsn``, ``parameters.bsn``, ``time.sim``, ``object.cnt``,
    ``codes.sft`` and each ``print.prt`` section) with one positional
    list-directed ``read`` (e.g. ``read (107,*,iostat=eof) bsn_cc`` in
    basin_read_cc.f90); the header row is skipped as a label. Columns
    are therefore matched by name (see :func:`expect_header_permissive`)
    with these rules: every column the model needs is required, other
    writers' labels for the same Fortran field are ``aliases``, fields
    that only some supported revisions have are ``optional``, and any
    other column is ``unknown_column`` drift. The value row must have
    one token per header column.

    Returns ``(tokens_by_name, value_line)``; optional columns the
    header lacks are absent from ``tokens_by_name``.
    """
    header_line = reader.next()
    idx_map, unknowns = expect_header_permissive(
        header_line, expected, path=path, aliases=aliases, optional=optional, trailing=None
    )
    value_line = reader.next()
    if len(value_line.tokens) != len(header_line.tokens):
        raise ParseError(
            path,
            value_line.line_no,
            f"expected {len(header_line.tokens)} values in the {file} value row "
            f"(one per header column), got {len(value_line.tokens)}",
        )
    record_unknown_columns(unknowns, value_line, file=file)
    return {name: value_line.tokens[pos] for name, pos in idx_map.items()}, value_line


def read_table(
    path: Path,
    expected: Sequence[str],
    parse_row: Callable[[Line, dict[str, int]], _ResultT],
    *,
    file: str,
    trailing: str | None = TRAILING_TEXT,
    strict: bool = False,
    optional: Collection[str] = (),
) -> tuple[str, tuple[_ResultT, ...]]:
    """Read a title + header + one-row-per-record table.

    The header goes through :func:`expect_header_permissive` (so extra
    columns are ``unknown_column`` drift and a ``description`` column
    must come last), then ``parse_row(line, idx_map)`` builds one record
    per remaining line. Returns ``(title, rows)``.

    ``strict=True`` keeps the exact-header check of :func:`expect_tokens`
    for tables not yet moved to the permissive rule; ``idx_map`` is then
    simply each expected name's position. ``optional`` columns may be
    absent (then they are absent from ``idx_map``), as in
    :func:`expect_header_permissive`.
    """
    reader = LineReader(path)
    title = reader.next().text
    header_line = reader.next()
    if strict:
        expect_tokens(header_line, tuple(expected), path=path)
        idx_map = {name: pos for pos, name in enumerate(expected)}
        unknowns: tuple[tuple[str, int], ...] = ()
    else:
        idx_map, unknowns = expect_header_permissive(
            header_line, expected, path=path, optional=optional, trailing=trailing
        )
    rows: list[_ResultT] = []
    first_row: Line | None = None
    while not reader.eof():
        line = reader.next()
        if first_row is None:
            first_row = line
        rows.append(parse_row(line, idx_map))
    record_unknown_columns(unknowns, first_row, file=file)
    return title, tuple(rows)


def parse_count_line(line: Line, *, path: Path, field: str) -> int:
    """Parse a line that holds only a declared record count (``>= 0``)."""
    if len(line.tokens) != 1:
        raise ParseError(
            path, line.line_no, f"expected single-integer {field}, got {list(line.tokens)}"
        )
    count = parse_int(line.tokens[0], path=path, line_no=line.line_no, field=field)
    if count < 0:
        raise ParseError(path, line.line_no, f"{field} must be >= 0, got {count}")
    return count


DECLARED_COUNT_COLUMN = "<declared count>"
"""Drift ``column`` for records found after a file's declared count."""


def read_declared(
    reader: LineReader,
    count: int,
    read_one: Callable[[LineReader], _ResultT],
    *,
    count_line: Line,
    noun: str,
    file: str,
    source_ref: str,
) -> tuple[_ResultT, ...]:
    """Read exactly the ``count`` records a file declares, as SWAT+ does.

    The SWAT+ readers of every counted file trust the count: they
    allocate that many records and loop exactly that many times
    (``do i = 1, mchg_par`` in cal_parm_read.f90, ``do i = 1, mdtbl`` in
    dtbl_lum_read.f90, and so on), never looking past it. So:

    - fewer records than declared raises :class:`ParseError` (SWAT+
      would run with uninitialised records);
    - lines left after the declared records are not parsed, because
      SWAT+ never reads them; they are recorded as one ``user_invalid``
      drift (column ``<declared count>``) so the user learns that part
      of the file is ignored.

    ``noun`` is the plural record name used in messages (``"rows"``,
    ``"groups"``, ``"tables"``). ``source_ref`` cites the Fortran reader.
    """
    path = reader.path
    records: list[_ResultT] = []
    for i in range(count):
        if reader.eof():
            raise ParseError(
                path,
                count_line.line_no,
                f"declared {count} {noun}, but the file ends after {i}",
            )
        records.append(read_one(reader))
    rest = reader.remaining()
    if rest:
        record_drift(
            DriftRecord(
                file=file,
                column=DECLARED_COUNT_COLUMN,
                observed=(
                    f"{len(rest)} line(s) after the {count} declared {noun}, "
                    f"from line {rest[0].line_no}"
                ),
                expected_by_fortran=f"exactly {count} {noun}; SWAT+ ignores what follows",
                category="user_invalid",
                source_ref=source_ref,
            )
        )
    return tuple(records)


def record_unknown_columns(
    unknowns: Sequence[tuple[str, int]],
    first_row: Line | None,
    *,
    file: str,
) -> None:
    """Record a ``DriftRecord(category="unknown_column")`` per extra header column.

    Samples ``observed`` from the first data row at the unknown column's
    position when available, otherwise ``"<no rows>"``. ``source_ref`` and
    ``expected_by_fortran`` are left as ``"<pending>"`` / ``"<pending source
    consultation>"``: the drift is a provisional marker until the column
    is checked against the upstream source and the record is promoted to
    ``spec_compliant``, ``tool_bug`` or ``user_invalid`` with a real
    reference.

    No-op when ``unknowns`` is empty or when no :class:`DriftRegistry` is
    active (the :func:`record_drift` call itself handles the latter).
    """
    for col_name, pos in unknowns:
        sample = (
            first_row.tokens[pos]
            if first_row is not None and pos < len(first_row.tokens)
            else "<no rows>"
        )
        record_drift(
            DriftRecord(
                file=file,
                column=col_name,
                observed=sample,
                expected_by_fortran="<pending source consultation>",
                category="unknown_column",
                source_ref="<pending>",
            )
        )


def parse_int(tok: str, *, path: Path, line_no: int, field: str) -> int:
    try:
        return int(tok)
    except ValueError as exc:
        raise ParseError(path, line_no, f"expected integer for {field!r}, got {tok!r}") from exc


def parse_float(tok: str, *, path: Path, line_no: int, field: str) -> float:
    try:
        return float(tok)
    except ValueError as exc:
        raise ParseError(path, line_no, f"expected float for {field!r}, got {tok!r}") from exc


def parse_int_tolerant(
    tok: str,
    *,
    path: Path,
    line_no: int,
    field: str,
) -> tuple[int, bool]:
    """Parse an integer that may have been serialized as a float by the writer.

    Returns ``(value, was_tolerant)``. ``was_tolerant`` is True when the
    token contained a decimal point but parsed to a whole-number float
    (e.g. ``"0.00000"`` → ``(0, True)``). Callers use the flag to emit
    a :class:`~swatplus_studio.diagnostics.drift.DriftRecord` noting the
    off-spec serialization — SWAT+ Editor < v3.1.0 wrote
    ``parameters.bsn.day_lag_max`` this way per its own changelog, and
    Fortran list-directed reads accept it silently.

    Anything with a non-zero fractional component or non-numeric garbage
    still raises :class:`ParseError` so genuinely bogus values surface.
    """
    try:
        return int(tok), False
    except ValueError:
        pass
    try:
        f = float(tok)
    except ValueError as exc:
        raise ParseError(path, line_no, f"expected integer for {field!r}, got {tok!r}") from exc
    if f.is_integer():
        return int(f), True
    raise ParseError(path, line_no, f"expected integer for {field!r}, got {tok!r}")


def parse_yn(tok: str, *, path: Path, line_no: int, field: str) -> bool:
    t = tok.strip().lower()
    if t == "y":
        return True
    if t == "n":
        return False
    raise ParseError(path, line_no, f"expected 'y' or 'n' for {field!r}, got {tok!r}")


def parse_nullable_str(tok: str) -> str | None:
    """SWAT+ writes the literal 'null' (any case) for unused file slots."""
    return None if tok.strip().lower() == "null" else tok


def parse_nullable_float(tok: str, *, path: Path, line_no: int, field: str) -> float | None:
    """Parse a float column that SWAT+ editor v3.0+ may write as literal ``null``.

    Real-world example: ``parameters.bsn`` rev.61.0.1 writes ``null`` for
    ``lin_sed`` / ``exp_sed`` when the user hasn't customised the sediment
    model. Falls back to :func:`parse_float` for anything else so a genuinely
    bogus value still raises a specific :class:`ParseError`.
    """
    if tok.strip().lower() == "null":
        return None
    return parse_float(tok, path=path, line_no=line_no, field=field)


def _row_count(result: object) -> int | None:
    """Best-effort row count for telemetry; ``None`` for single-row files."""
    if isinstance(result, pd.DataFrame):
        return len(result)
    rows = getattr(result, "rows", None)
    if isinstance(rows, tuple):
        return len(rows)
    filenames = getattr(result, "filenames", None)
    if isinstance(filenames, tuple):
        return len(filenames)
    return None


def timed_parse(name: str, parser: Callable[[Path], _ResultT], path: Path) -> _ResultT:
    """Parse ``path``, emitting ``file_parsed`` on success or ``parse_error`` on failure.

    Shared by the input orchestrator (:mod:`swatplus_studio.parser.txtinout`)
    and the outputs namespace so both emit the same event shape. The
    exception is re-raised unchanged; callers decide whether to tolerate it.
    """
    t0 = time.perf_counter()
    try:
        result = parser(path)
    except Exception as exc:
        fields: dict[str, Any] = {"filename": name, "exception": type(exc).__name__}
        # ParseError carries the 1-based line number of the offending line;
        # emit it so log readers can jump straight to the problem.
        if isinstance(exc, ParseError):
            fields["line"] = exc.line_no
        telemetry.emit("parse_error", **fields)
        raise
    duration_ms = round((time.perf_counter() - t0) * 1000)
    telemetry.emit(
        "file_parsed",
        filename=name,
        rows=_row_count(result),
        duration_ms=duration_ms,
    )
    return result


def validate_or_raise(
    model_cls: type[_ModelT],
    data: dict[str, Any],
    *,
    path: Path,
    line_no: int,
) -> _ModelT:
    """Construct ``model_cls(**data)``, wrapping ValidationError as ParseError.

    Pydantic's default ``ValidationError`` string is multi-line and never
    names the file it came from. Wrapping it as :class:`ParseError` pins
    the offending file and line, so users (and the telemetry ``parse_error``
    event emitted from :mod:`swatplus_studio.parser.txtinout`) see a single-line
    ``<path>:<line>: <reason>`` instead of a bare
    ``2 validation errors for TimeSim``.
    """
    try:
        return model_cls(**data)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise ParseError(path, line_no, details) from exc
