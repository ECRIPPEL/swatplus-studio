"""Pre-run ``wx.*`` diagnostic checks for weather-input consistency.

The SWAT+ climate wiring is spread across two layers: the per-station
table ``weather-sta.cli`` names a filename for each of five observed
variables (``pcp``, ``tmp``, ``slr``, ``hmd``, ``wnd``), and the
per-variable index files (``pcp.cli`` ...) list every filename the
simulator should open. Both must agree — a filename present on a
station row but absent from the matching index is silently ignored by
SWAT+ (the variable falls through to WGN), and a filename present in
the index but missing from disk is created empty when SWAT+ opens it,
which ends the read of that index: the stations of that file and of the
files listed after it get no data.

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

from swatplus_studio.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    from swatplus_studio.parser.txtinout import TxtInOutProject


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


_NAMED = 8  # file and station names listed in a finding; the rest are counted


def _listed(items: list[str]) -> str:
    hidden = len(items) - _NAMED
    return ", ".join(items[:_NAMED]) + (f" (+{hidden} more)" if hidden > 0 else "")


def _missing_series(project: TxtInOutProject, var: str, cli_name: str) -> CheckResult | None:
    """Reverse gaps of one index: the files it lists that SWAT+ will not find, in one result."""
    cli = getattr(project, f"{var}_cli")
    declared = _declared_path(project, var)
    files = list(cli.filenames)
    missing = [f for f in files if not (project.folder / _opened_name(declared, f)).is_file()]
    if not missing:
        return None
    first = missing[0]
    position = files.index(first) + 1
    lost = len(files) - position + 1
    opened = _opened_name(declared, first)
    if declared is None:
        where = f"{len(missing)} of the {len(files)} files {cli_name} lists are not in the project folder"
    else:
        where = (
            f"{len(missing)} of the {len(files)} files {cli_name} lists are not where SWAT+ "
            f"opens them: file.cio sets {var}_path to {declared!r}, so SWAT+ opens {opened!r}, "
            f"which does not exist{_path_hint(declared)}"
        )
    reason = (
        f"{where}. Missing: {_listed(missing)}. SWAT+ does not stop: opening a missing file "
        f"creates it empty and the read of {cli_name} ends there, so from {first} (file "
        f"{position} of {len(files)}) on, {lost} file(s) give no data and their stations take "
        f"{var} from the weather generator"
    )
    evidence: dict[str, Any] = {
        "reason": reason,
        "index": cli_name,
        "missing": missing,
        "first_missing": first,
        "opened": opened,
        "files_without_data": lost,
    }
    if declared is not None:
        evidence.update({"path_line": f"{var}_path", "declared_path": declared})
    return CheckResult(location=cli_name, evidence=evidence)


def _unlisted(project: TxtInOutProject, var: str, cli_name: str) -> CheckResult | None:
    """Forward gaps of one variable: stations naming a file the index does not list."""
    assert project.weather_sta is not None
    index = set(getattr(project, f"{var}_cli").filenames)
    rows = [
        (row.name, getattr(row, var))
        for row in project.weather_sta.rows
        if getattr(row, var) not in (None, "sim") and getattr(row, var) not in index
    ]
    if not rows:
        return None
    reason = (
        f"{len(rows)} weather station(s) of weather-sta.cli name a {var} file that {cli_name} "
        f"does not list: {_listed([f'{name} ({value})' for name, value in rows])}. SWAT+ does "
        f"not find those files, so the stations take {var} from the weather generator (only "
        "diagnostics.out notes it)"
    )
    return CheckResult(
        location="weather-sta.cli",
        evidence={
            "reason": reason,
            "variable": var,
            "index": cli_name,
            "stations": [name for name, _ in rows],
        },
    )


@register_check("wx_source_consistency")
def wx_source_consistency(project: TxtInOutProject) -> list[CheckResult]:
    """Cross-check ``weather-sta.cli`` against each per-variable index.

    Two failure modes, one finding per variable for each:

    * **Forward gap**: stations name an observed file for a variable that
      the variable's index does not list. SWAT+ treats those stations as
      generated for that variable, so the observed record never reaches
      the model.
    * **Reverse gap**: files a ``*.cli`` index lists are not where SWAT+
      will open them (the project folder, or the folder the variable's
      ``file.cio`` path line declares). SWAT+ creates the first one empty
      (``open`` without a status), the read of the index stops there, and
      that file and every one listed after it give no data.

    Variables whose index file is ``None`` are skipped entirely: that
    ``.cli`` file is optional at the project level.
    """
    results: list[CheckResult] = []
    if project.weather_sta is None:
        return results
    for var, cli_attr, cli_name in _WX_VAR_FILES:
        if getattr(project, cli_attr) is None:
            continue
        for result in (_unlisted(project, var, cli_name), _missing_series(project, var, cli_name)):
            if result is not None:
                results.append(result)
    return results


__all__ = ["wx_source_consistency"]
