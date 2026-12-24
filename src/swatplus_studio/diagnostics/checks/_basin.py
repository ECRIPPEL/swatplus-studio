"""Shared helpers for the SWAT+ Editor check port on basin average-annual outputs.

The ``nb.*``, ``pw.*`` and ``ls.*`` checks read the one basin row of
``basin_nb_aa``, ``basin_pw_aa`` and ``basin_ls_aa`` as the Editor does
(``get_or_none()``), and report the Editor's warning text verbatim
followed by the numbers behind it. ``wb.*`` keeps its own helpers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pandas as pd

from swatplus_studio.diagnostics.registry import CheckResult

if TYPE_CHECKING:
    from swatplus_studio.parser.txtinout import TxtInOutProject

EDITOR_SOURCE = (
    "https://github.com/swat-model/swatplus-editor/blob/"
    "c234440344e4bf2072bccb536a666d7cc111584b/src/api/actions/get_swatplus_check.py"
)


def basin_values(
    project: TxtInOutProject, output: str, columns: tuple[str, ...]
) -> tuple[str, dict[str, float]] | CheckResult:
    """``(basin name, {column: value})`` from the first row of ``outputs.<output>``.

    A column the run did not write is absent or ``NaN``; the rule then
    reports once, at info severity, why it went quiet. The rule's
    ``requires`` gates on the output itself.
    """
    df = getattr(project.outputs, output)
    assert df is not None  # rule.requires gates on the output
    row = None if df.empty else df.iloc[0]
    missing = [c for c in columns if row is None or c not in df.columns or pd.isna(row[c])]
    if row is None or missing:
        return skip(
            output,
            f"rule requires {', '.join(repr(c) for c in columns)} in {output}.txt; "
            f"column(s) {missing!r} not present in this run, skipping",
            missing_columns=tuple(missing),
        )
    name = str(row["name"]) if "name" in df.columns and not pd.isna(row["name"]) else "basin"
    return name, {c: float(row[c]) for c in columns}


def skip(output: str, reason: str, **evidence: Any) -> CheckResult:
    """Info finding telling the user why a rule could not evaluate."""
    return CheckResult(
        location=f"{output}.txt", severity="info", evidence={"reason": reason, **evidence}
    )


def editor_warning(
    output: str, name: str, editor_message: str, detail: str, **evidence: Any
) -> CheckResult:
    """Warning carrying the Editor's text verbatim, then the numbers behind it."""
    return CheckResult(
        location=f"{output}.txt:{name}",
        evidence={
            "reason": f"{editor_message} (basin {name!r}: {detail})",
            "editor_message": editor_message,
            "name": name,
            **{
                key: round(value, 4) if isinstance(value, float) else value
                for key, value in evidence.items()
            },
        },
    )


def low_high(
    value: float, low: float, high: float, low_message: str, high_message: str
) -> tuple[str, str] | None:
    """The Editor's ``if value > high ... elif value < low`` pair: ``(message, limit)`` or None."""
    if value > high:
        return high_message, f"above {high:g}"
    if value < low:
        return low_message, f"below {low:g}"
    return None
