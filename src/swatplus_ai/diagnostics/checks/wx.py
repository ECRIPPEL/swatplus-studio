"""Pre-run ``wx.*`` diagnostic checks for weather-input consistency.

The SWAT+ climate wiring is spread across two layers: the per-station
table ``weather-sta.cli`` names a filename for each of five observed
variables (``pcp``, ``tmp``, ``slr``, ``hmd``, ``wnd``), and the
per-variable index files (``pcp.cli`` ...) list every filename the
simulator should open. Both must agree — a filename present on a
station row but absent from the matching index is silently ignored by
SWAT+ (the variable falls through to WGN), and a filename present in
the index but missing from disk aborts the run partway.

The series files an index lists are opened through the directory that
``file.cio`` declares for the variable: the ``pcp_path`` .. ``wnd_path``
lines, which the I/O docs (file.cio page) describe as "the climate file
directories if these are stored in a folder other than the project
TxtInOut folder", ``null`` meaning the TxtInOut folder itself.
``readcio_read.f90`` reads each line list-directed
(``read (107,*) name, in_path_pcp``) into a ``character(len=80)``
variable, and the readers (``cli_pmeas.f90`` .. ``cli_wmeas.f90``) open
the index entry as-is when that variable is ``"null"`` and as
``TRIM(ADJUSTL(path))//filename`` otherwise: plain concatenation, no
separator added, relative to the folder SWAT+ runs in (TxtInOut).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Final

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject


_WX_VAR_FILES: tuple[tuple[str, str, str], ...] = (
    ("pcp", "pcp_cli", "pcp.cli"),
    ("tmp", "tmp_cli", "tmp.cli"),
    ("slr", "slr_cli", "slr.cli"),
    ("hmd", "hmd_cli", "hmd.cli"),
    ("wnd", "wnd_cli", "wnd.cli"),
)

# ``character(len=80)`` components of ``input_path_pcp`` .. ``input_path_wnd``
# in input_file_module.f90 (tag 61.0.2.61).
_PATH_LEN: Final = 80

# Value separators that end an undelimited list-directed character value.
# A slash also ends the whole read; upstream works around it for
# ``out_path`` only ("avoid '/' termination in list-directed input",
# readcio_read.f90), not for the weather paths.
_LIST_DIRECTED_SEPARATORS: Final = re.compile(r"[,/]")

_QUOTES: Final = ("'", '"')


def _list_directed_value(token: str) -> str:
    """Value a list-directed ``read`` stores from ``token`` into a weather path.

    A value in matching quotes is taken whole (separators included); an
    unquoted one stops at the first comma or slash. Either way only the
    first :data:`_PATH_LEN` characters fit the Fortran variable.
    """
    if len(token) >= 2 and token[0] in _QUOTES and token[-1] == token[0]:
        value = token[1:-1]
    else:
        value = _LIST_DIRECTED_SEPARATORS.split(token, maxsplit=1)[0]
    return value[:_PATH_LEN].strip()


def _declared_path(project: TxtInOutProject, var: str) -> str | None:
    """The ``<var>_path`` token of ``file.cio``, or None when it is null or absent."""
    section = project.file_cio.section(f"{var}_path")
    if section is None or not section.files:
        return None
    return section.files[0]


def _opened_name(declared: str | None, filename: str) -> str:
    """Name SWAT+ opens, relative to TxtInOut, for index entry ``filename``."""
    if declared is None:
        return filename
    prefix = _list_directed_value(declared)
    if prefix == "null":
        return filename
    return prefix + filename


def _path_hint(declared: str) -> str:
    """Why a declared weather path may not lead where the user meant, or ``""``."""
    quoted = len(declared) >= 2 and declared[0] in _QUOTES and declared[-1] == declared[0]
    if not quoted and _LIST_DIRECTED_SEPARATORS.search(declared):
        return (
            "; SWAT+ stops reading the path at the first '/' or ',', so write it "
            "with '\\' separators or in quotes"
        )
    value = declared[1:-1] if quoted else declared
    if len(value) > _PATH_LEN:
        return f"; SWAT+ keeps only the first {_PATH_LEN} characters of the path"
    if value != "null" and not value.endswith(("/", "\\")):
        return (
            "; SWAT+ appends the file name to the path without a separator, "
            "so the path should end with one"
        )
    return ""


def _missing_series(
    project: TxtInOutProject, var: str, cli_name: str, fname: str
) -> CheckResult | None:
    """Reverse-gap result for index entry ``fname``, or None when SWAT+ will find it."""
    declared = _declared_path(project, var)
    opened = _opened_name(declared, fname)
    if (project.folder / opened).is_file():
        return None
    evidence: dict[str, Any] = {"index": cli_name, "filename": fname}
    if declared is None:
        reason = (
            f"{cli_name} references {fname!r}, but the file is not present in the project folder"
        )
    else:
        reason = (
            f"{cli_name} references {fname!r}; file.cio sets {var}_path to {declared!r}, "
            f"so SWAT+ opens {opened!r}, which does not exist{_path_hint(declared)}"
        )
        evidence.update({"path_line": f"{var}_path", "declared_path": declared, "opened": opened})
    return CheckResult(location=f"{cli_name}:{fname}", evidence={"reason": reason, **evidence})


@register_check("wx_source_consistency")
def wx_source_consistency(project: TxtInOutProject) -> list[CheckResult]:
    """Cross-check ``weather-sta.cli`` against each per-variable index.

    Two failure modes, both reported as distinct findings:

    * **Forward gap** — station row names an observed filename for a
      variable, but that filename is absent from the per-variable index.
      SWAT+ silently treats the station as WGN-simulated for that
      variable, making runs look healthy while the observed record
      never reaches the simulator.
    * **Reverse gap** — a filename listed in a ``*.cli`` index file is
      not where SWAT+ will open it: the project folder, or the
      directory the variable's ``file.cio`` path line declares. SWAT+
      aborts partway through the run after having already consumed
      wall time.

    Variables whose index file is ``None`` are skipped entirely — that
    ``.cli`` file is optional at the project level.
    """
    results: list[CheckResult] = []
    if project.weather_sta is None:
        return results
    for var, cli_attr, cli_name in _WX_VAR_FILES:
        cli = getattr(project, cli_attr)
        if cli is None:
            continue
        index = set(cli.filenames)
        for row in project.weather_sta.rows:
            value = getattr(row, var)
            if value is None or value == "sim":
                continue
            if value not in index:
                reason = (
                    f"weather-sta.cli row {row.name!r}: {var}={value!r} is not listed in {cli_name}"
                )
                results.append(
                    CheckResult(
                        location=f"weather-sta.cli:{row.name}:{var}",
                        evidence={
                            "reason": reason,
                            "station": row.name,
                            "variable": var,
                            "filename": value,
                            "index": cli_name,
                        },
                    ),
                )
        for fname in cli.filenames:
            missing = _missing_series(project, var, cli_name, fname)
            if missing is not None:
                results.append(missing)
    return results


__all__ = ["wx_source_consistency"]


@register_check("wx_netcdf_weather")
def wx_netcdf_weather(project: TxtInOutProject) -> CheckResult | None:
    """Report a netCDF weather setup, which SWAT+ up to 62.0.1 does not read.

    SWAT+ Editor 3.2.0 and newer (``File_cio.write`` in
    ``src/api/fileio/config.py``) write, for netCDF weather, the station
    table ``netcdf.ncw`` into climate slot 1 (where SWAT+ reads
    ``weather-sta.cli``), null into the ``pcp.cli`` .. ``wnd.cli`` slots
    and the ``.nc`` file name into the five ``<var>_path`` lines. The
    SWAT+ source has no netCDF reader up to 62.0.1 (``cli_staread.f90``
    reads climate slot 1 as ``weather-sta.cli``; the build links no
    netCDF library), and the Editor changelog says netCDF weather needs
    a later model version. The parser does not read ``netcdf.ncw`` as
    ``weather-sta.cli``, so the weather rules are skipped.
    """
    # Climate slot 1, ``in_cli%weat_sta``. No runtime import of the parser
    # here: the parser imports the diagnostics package (drift records).
    climate = project.file_cio.section("climate")
    stations = climate.files[0] if climate is not None and climate.files else None
    if stations is None or not stations.lower().endswith(".ncw"):
        return None
    nc_files = sorted(
        {
            path
            for var, _, _ in _WX_VAR_FILES
            if (path := _declared_path(project, var)) is not None and path.lower().endswith(".nc")
        }
    )
    return CheckResult(
        location="file.cio",
        evidence={
            "stations": stations,
            "nc_files": ", ".join(nc_files) if nc_files else "none named",
        },
    )
