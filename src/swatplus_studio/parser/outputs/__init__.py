"""SWAT+ output-file parsers: annual-average summaries and daily / monthly series.

This subpackage sits alongside ``parser/inputs/`` but is intentionally
different in shape: inputs are validated pydantic row-models, whereas
outputs are pandas DataFrames. The motivation is Tier A of a three-tier
output design: the per-year / annual-average files are small (one row
per basin / HRU / channel / aquifer / reservoir / wetland) and are read
eagerly into DataFrames for downstream analysis. Per-timestep Tier B
files (daily / monthly channel and aquifer series) are read lazily
through :mod:`.series`: converted once to a parquet cache in the
project, then read with pyarrow filters. Tier C streaming is for
flow_duration / hydrograph detail.

``OutputsNamespace`` bundles the DataFrames produced by the 13
annual-average parsers and exposes a :meth:`read` constructor that
tolerates missing files: a TxtInOut folder whose simulation hasn't been run yet, or one
that only prints a subset of outputs, is still parseable. It also
tolerates broken ones: a run that aborted early can leave a truncated
output behind, and that must not stop a pre-run setup check. Each
:class:`OutputParseError` turns its field into ``None`` and lands in
:attr:`OutputsNamespace.errors`; input-file errors are not caught here.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict

from swatplus_studio.parser._base import timed_parse
from swatplus_studio.parser.outputs._base import OutputHeader, OutputParseError, read_output_header
from swatplus_studio.parser.outputs.aquifer_aa import parse_aquifer_aa
from swatplus_studio.parser.outputs.basin_crop_yld import parse_basin_crop_yld
from swatplus_studio.parser.outputs.basin_ls_aa import parse_basin_ls_aa
from swatplus_studio.parser.outputs.basin_nb_aa import parse_basin_nb_aa
from swatplus_studio.parser.outputs.basin_pw_aa import parse_basin_pw_aa
from swatplus_studio.parser.outputs.basin_sd_cha_aa import parse_basin_sd_cha_aa
from swatplus_studio.parser.outputs.basin_wb_aa import parse_basin_wb_aa
from swatplus_studio.parser.outputs.channel_sd_aa import parse_channel_sd_aa
from swatplus_studio.parser.outputs.channel_sdmorph_aa import parse_channel_sdmorph_aa
from swatplus_studio.parser.outputs.hru_ls_aa import parse_hru_ls_aa
from swatplus_studio.parser.outputs.hru_nb_aa import parse_hru_nb_aa
from swatplus_studio.parser.outputs.hru_pw_aa import parse_hru_pw_aa
from swatplus_studio.parser.outputs.hru_wb_aa import parse_hru_wb_aa
from swatplus_studio.parser.outputs.recall_aa import parse_recall_aa
from swatplus_studio.parser.outputs.reservoir_aa import parse_reservoir_aa
from swatplus_studio.parser.outputs.series import (
    SERIES_NAMES,
    OutputSeries,
    SeriesAccessor,
    SeriesName,
    _read_files_out,
    pivot_objects,
    series_cache_dir,
)
from swatplus_studio.parser.outputs.wetland_aa import parse_wetland_aa


def _optional_output(
    folder: Path,
    name: str,
    parser: Callable[[Path], pd.DataFrame],
    errors: list[tuple[str, str]],
) -> pd.DataFrame | None:
    """Parse ``folder / name`` into a DataFrame; ``None`` if absent or broken.

    Emits ``file_parsed`` (or ``parse_error``) through the same wrapper as
    the input files when the file is present. Absent files stay silent:
    a project whose simulation hasn't been run shouldn't fill the log
    with misses. An :class:`OutputParseError` is appended to ``errors``
    as ``(name, message)`` instead of propagating.
    """
    p = folder / name
    if not p.is_file():
        return None
    try:
        return timed_parse(name, parser, p)
    except OutputParseError as exc:
        errors.append((name, str(exc)))
        return None


_PARSERS: tuple[tuple[str, Callable[[Path], pd.DataFrame]], ...] = (
    ("basin_wb_aa", parse_basin_wb_aa),
    ("basin_pw_aa", parse_basin_pw_aa),
    ("basin_ls_aa", parse_basin_ls_aa),
    ("basin_nb_aa", parse_basin_nb_aa),
    ("hru_wb_aa", parse_hru_wb_aa),
    ("hru_pw_aa", parse_hru_pw_aa),
    ("hru_ls_aa", parse_hru_ls_aa),
    ("hru_nb_aa", parse_hru_nb_aa),
    ("channel_sd_aa", parse_channel_sd_aa),
    ("channel_sdmorph_aa", parse_channel_sdmorph_aa),
    ("aquifer_aa", parse_aquifer_aa),
    ("reservoir_aa", parse_reservoir_aa),
    ("wetland_aa", parse_wetland_aa),
    ("basin_sd_cha_aa", parse_basin_sd_cha_aa),
    ("recall_aa", parse_recall_aa),
    ("basin_crop_yld_yr", parse_basin_crop_yld),
)
"""``(field, parser)`` pairs; each field is read from ``<field>.txt``."""


class OutputsNamespace(BaseModel):
    """Annual-average / yearly output DataFrames for a TxtInOut project.

    Every field is optional: a project whose simulation has not been run
    yet, or whose ``print.prt`` suppresses a given output, will simply
    have ``None`` for the missing attributes.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    folder: Path

    basin_wb_aa: pd.DataFrame | None = None
    basin_pw_aa: pd.DataFrame | None = None
    basin_ls_aa: pd.DataFrame | None = None
    basin_nb_aa: pd.DataFrame | None = None

    hru_wb_aa: pd.DataFrame | None = None
    hru_pw_aa: pd.DataFrame | None = None
    hru_ls_aa: pd.DataFrame | None = None
    hru_nb_aa: pd.DataFrame | None = None

    channel_sd_aa: pd.DataFrame | None = None
    channel_sdmorph_aa: pd.DataFrame | None = None

    aquifer_aa: pd.DataFrame | None = None
    reservoir_aa: pd.DataFrame | None = None
    wetland_aa: pd.DataFrame | None = None
    # The basin's channels added up, and the point sources / inlets.
    basin_sd_cha_aa: pd.DataFrame | None = None
    recall_aa: pd.DataFrame | None = None

    # Yearly harvested area and yield per plant (small: one row per plant
    # and year), read eagerly like the ``_aa`` files.
    basin_crop_yld_yr: pd.DataFrame | None = None

    # ``(filename, message)`` for each output file that exists but could
    # not be parsed; its field above is ``None``.
    errors: tuple[tuple[str, str], ...] = ()

    @classmethod
    def read(cls, folder: Path) -> OutputsNamespace:
        """Parse every known annual-average output file in ``folder``.

        Each frame's ``attrs["listed_in_files_out"]`` says whether the run
        that wrote the folder's ``files_out.out`` listed the file: ``False``
        marks a file left by an earlier run, ``None`` a folder without
        ``files_out.out``.
        """
        folder = Path(folder)
        if not folder.is_dir():
            raise NotADirectoryError(f"Outputs folder not found: {folder}")

        errors: list[tuple[str, str]] = []
        frames = {
            field: _optional_output(folder, f"{field}.txt", parser, errors)
            for field, parser in _PARSERS
        }
        listed = _read_files_out(folder / "files_out.out")
        for field, frame in frames.items():
            if frame is not None:
                frame.attrs["listed_in_files_out"] = (
                    None if listed is None else f"{field}.txt" in listed
                )
        return cls(folder=folder, errors=tuple(errors), **frames)


__all__ = [
    "SERIES_NAMES",
    "OutputHeader",
    "OutputParseError",
    "OutputSeries",
    "OutputsNamespace",
    "SeriesAccessor",
    "SeriesName",
    "parse_aquifer_aa",
    "parse_basin_crop_yld",
    "parse_basin_ls_aa",
    "parse_basin_nb_aa",
    "parse_basin_pw_aa",
    "parse_basin_sd_cha_aa",
    "parse_basin_wb_aa",
    "parse_channel_sd_aa",
    "parse_channel_sdmorph_aa",
    "parse_hru_ls_aa",
    "parse_hru_nb_aa",
    "parse_hru_pw_aa",
    "parse_hru_wb_aa",
    "parse_recall_aa",
    "parse_reservoir_aa",
    "parse_wetland_aa",
    "pivot_objects",
    "read_output_header",
    "series_cache_dir",
]
