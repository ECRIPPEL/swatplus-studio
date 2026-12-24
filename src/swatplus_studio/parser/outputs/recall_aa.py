"""Parser for ``recall_aa.txt``: point sources and inlets, average annual.

One row per recall object (a point source or an inlet read from
``recall.rec``) with its average annual load: ``flo`` (m3/s), ``sed``
(tons), ``orgn``, ``sedp``, ``no3``, ``solp``, ``nh3``, ``no2`` (kg) and
the other constituents. The rows start with ``jday mon day yr name
type``, not the ``unit gis_id name`` of the other ``_aa`` files, so this
reader maps the header by name and keeps every column it finds: the
identifiers as text or integers, the rest as numbers. A file with the
header only (no recall object) gives an empty frame with those columns.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from swatplus_studio.parser.outputs._base import OutputParseError

_TEXT = ("name", "type")
_INTEGERS = ("jday", "mon", "day", "yr")


def parse_recall_aa(path: Path) -> pd.DataFrame:
    """Parse ``recall_aa.txt`` into a DataFrame."""
    path = Path(path)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 3:
        raise OutputParseError(path, 0, f"file has {len(lines)} line(s); expected at least 3")
    header = lines[1].split()
    missing = [c for c in (*_INTEGERS, *_TEXT) if c not in header]
    if missing:
        raise OutputParseError(path, 2, f"header lacks {missing}")
    rows: list[list[str]] = []
    for number, line in enumerate(lines[3:], start=4):
        if not line.strip():
            continue
        tokens = line.split()
        if len(tokens) != len(header):
            raise OutputParseError(
                path, number, f"{len(tokens)} values for the {len(header)} header columns"
            )
        rows.append(tokens)
    frame = pd.DataFrame(rows, columns=header)
    for column in header:
        if column in _INTEGERS:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("Int64")
        elif column not in _TEXT:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame.attrs["title"] = lines[0].rstrip()
    frame.attrs["source_path"] = str(path)
    return frame
