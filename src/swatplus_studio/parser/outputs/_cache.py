"""Parquet cache for the output series: meta file, validity, atomic rebuild.

One parquet file and one meta file per series, in the cache directory
of its TxtInOut (``<state>/cache/outputs/<scenario>/`` or
``.../TxtInOut/``, see :func:`~swatplus_studio.parser.outputs.series.series_cache_dir`):

* ``<stem>.parquet``: the converted rows (:mod:`._convert`);
* ``<stem>.meta.json``: :class:`SeriesMeta`.

A cached copy is used only when its meta parses, ``reader_version``
matches :data:`READER_VERSION`, the source file name, kind, size and
``mtime_ns`` match the file on disk, the file's current header equals
the recorded one, and the parquet exists. Anything else rebuilds it.
There is no content hash: hashing a 350 MB file on every open costs
seconds, and SWAT+ or the Toolbox rewriting an output changes its size
and ``mtime_ns``.

Writes are atomic: the parquet goes to ``<stem>.parquet.tmp`` and is
renamed with ``os.replace``, then the meta the same way, last, so a
parquet without a valid meta is never trusted. The cache is regenerable;
deleting ``cache/outputs/`` is always safe.
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from swatplus_studio import __version__, telemetry
from swatplus_studio.parser._base import ParseError
from swatplus_studio.parser.outputs import _convert
from swatplus_studio.parser.outputs._base import OutputHeader

READER_VERSION: Final = 1
"""Bumped whenever tokenization, typing or the parquet schema change."""

SourceKind = Literal["txt", "csv"]


class SeriesMeta(BaseModel):
    """Contents of ``<stem>.meta.json``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reader_version: int
    source: str  # file name, e.g. ``channel_sdmorph_day.txt``
    source_kind: SourceKind
    source_size: int
    source_mtime_ns: int
    header: tuple[str, ...]
    units: tuple[str, ...]  # raw tokens of the units line
    rows: int
    non_numeric_tokens: int
    objects: tuple[str, ...]
    date_min: date
    date_max: date
    swatplus_studio_version: str
    created_at: datetime


def source_kind(path: Path) -> SourceKind:
    return "csv" if path.suffix.lower() == ".csv" else "txt"


def load_valid_meta(meta_path: Path, parquet: Path, header: OutputHeader) -> SeriesMeta | None:
    """Return the meta when the cached parquet still matches its source, else ``None``."""
    try:
        meta = SeriesMeta.model_validate_json(meta_path.read_bytes())
    except (OSError, ValidationError):
        return None
    source = header.path
    st = source.stat()
    valid = (
        meta.reader_version == READER_VERSION
        and meta.source == source.name
        and meta.source_kind == source_kind(source)
        and meta.source_size == st.st_size
        and meta.source_mtime_ns == st.st_mtime_ns
        and meta.header == header.header
        and parquet.is_file()
    )
    return meta if valid else None


def build(
    header: OutputHeader, *, columns: Sequence[str], parquet: Path, meta_path: Path
) -> SeriesMeta:
    """Convert ``header.path`` into ``parquet`` and write its meta; return the meta.

    Emits ``file_parsed`` (file name, row count, duration) on success and
    ``parse_error`` on failure, with the same fields as the input files.
    The size and ``mtime_ns`` are taken before converting, so a file
    rewritten during the conversion fails the next validity check.
    """
    source = header.path
    st = source.stat()
    parquet.parent.mkdir(parents=True, exist_ok=True)
    tmp = parquet.with_name(parquet.name + ".tmp")
    # The old meta goes first: from here until the new meta is written,
    # the parquet on disk has no meta and is never trusted.
    meta_path.unlink(missing_ok=True)
    t0 = time.perf_counter()
    try:
        result = _convert.convert_to_parquet(header, columns=columns, dest=tmp)
        os.replace(tmp, parquet)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        fields: dict[str, Any] = {"filename": source.name, "exception": type(exc).__name__}
        if isinstance(exc, ParseError):
            fields["line"] = exc.line_no
        telemetry.emit("parse_error", **fields)
        raise
    meta = SeriesMeta(
        reader_version=READER_VERSION,
        source=source.name,
        source_kind=source_kind(source),
        source_size=st.st_size,
        source_mtime_ns=st.st_mtime_ns,
        header=header.header,
        units=header.units,
        rows=result.rows,
        non_numeric_tokens=result.non_numeric_tokens,
        objects=result.objects,
        date_min=result.date_min,
        date_max=result.date_max,
        swatplus_studio_version=__version__,
        created_at=datetime.now(UTC),
    )
    _write_atomic(meta_path, meta.model_dump_json(indent=2).encode("utf-8"))
    telemetry.emit(
        "file_parsed",
        filename=source.name,
        rows=result.rows,
        duration_ms=round((time.perf_counter() - t0) * 1000),
    )
    return meta


def discard(parquet: Path, meta_path: Path) -> None:
    """Delete one cached series (meta first, so a half-deleted pair is never valid)."""
    meta_path.unlink(missing_ok=True)
    parquet.unlink(missing_ok=True)


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
