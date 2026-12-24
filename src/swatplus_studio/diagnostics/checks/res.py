"""Post-run ``res.*`` checks: the SWAT+ Editor check, Reservoirs section.

A port of the per-reservoir part of ``get_res()`` in the Editor's
``src/api/actions/get_swatplus_check.py`` (swatplus-editor commit
``c234440344e4bf2072bccb536a666d7cc111584b``, the commit the ``wb.*``
rules port), on the rows of ``reservoir_aa``: the trapping efficiency of
sediment (``sed``), nitrogen (``orgn + no3 + no2 + nh3``) and phosphorus
(``sedp + solp``), ``(in - out) / in`` in percent, and the evaporation
and seepage losses as a share of the stored water (``flo_stor``). As the
Editor does, each warning is given once for all the reservoirs it
applies to, here with their names (at most 20) and values.

The texts and thresholds are the Editor's, verbatim. Some quote other
numbers than the code uses: evaporation below 5 % reads "less than 2%",
above 50 % "more than 30%", and seepage above 25 % "more than 10%"; the
texts are kept and each finding names the threshold used. Deviations,
limited to what the Editor's numbers do not define: a reservoir with no
inflow of a constituent has no trapping efficiency for it, and one with
no stored water no loss shares, so it is left out of those checks (the
Editor counts them as 0 %). The volume trend checks, which need
``reservoir_yr``, are not ported.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from swatplus_studio.diagnostics.registry import CheckResult, register_check, threshold

if TYPE_CHECKING:
    import pandas as pd

    from swatplus_studio.parser.txtinout import TxtInOutProject

_MAX_LISTED = 20
_N = ("orgn", "no3", "no2", "nh3")
_P = ("sedp", "solp")


def _sum(row: Any, names: tuple[str, ...], side: str) -> float:
    return float(sum(float(row[f"{n}_{side}"]) for n in names))


def _trapping(names: tuple[str, ...]) -> Callable[[Any], float | None]:
    def value(row: Any) -> float | None:
        inflow, outflow = _sum(row, names, "in"), _sum(row, names, "out")
        return None if inflow == 0 else (inflow - outflow) / inflow * 100

    return value


def _loss(column: str) -> Callable[[Any], float | None]:
    def value(row: Any) -> float | None:
        stored = float(row["flo_stor"])
        return None if stored == 0 else float(row[column]) / stored * 100

    return value


def _check(
    project: TxtInOutProject,
    columns: tuple[str, ...],
    value: Callable[[Any], float | None],
    tests: tuple[tuple[str, Callable[[float], bool], str], ...],
    what: str,
) -> list[CheckResult]:
    frame: pd.DataFrame | None = project.outputs.reservoir_aa
    assert frame is not None  # rule.requires gates on outputs.reservoir_aa
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        return [
            CheckResult(
                location="reservoir_aa.txt",
                severity="info",
                evidence={"reason": f"rule requires {missing!r} in reservoir_aa.txt, skipping"},
            )
        ]
    values = [(str(row["name"]), value(row)) for _, row in frame.iterrows()]
    stale = (
        " reservoir_aa.txt is not listed in files_out.out, so it may come from an earlier run."
        if frame.attrs.get("listed_in_files_out") is False
        else ""
    )
    results = []
    for text, fires, limit in tests:
        hit = [(name, v) for name, v in values if v is not None and fires(v)]
        if not hit:
            continue
        listed = ", ".join(f"{name} {v:.1f} %" for name, v in hit[:_MAX_LISTED])
        more = len(hit) - _MAX_LISTED
        listed += f" and {more} more" if more > 0 else ""
        results.append(
            CheckResult(
                location="reservoir_aa.txt",
                evidence={
                    "reason": f"{text} ({what} {limit} at {len(hit)} reservoirs: {listed}).{stale}",
                    "editor_message": text,
                    "reservoirs": len(hit),
                },
            )
        )
    return results


def _io(names: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(f"{n}_{side}" for n in names for side in ("in", "out"))


@register_check("res_sediment_trapping")
def res_sediment_trapping(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: sediment trapping efficiency below 40 % or above 98 %."""
    return _check(
        project,
        ("name", "sed_in", "sed_out"),
        _trapping(("sed",)),
        (
            (
                "Sediment trapping efficiency less than 40% at one or more reservoirs",
                lambda v: v < threshold("low"),
                f"below {threshold('low'):g} %",
            ),
            (
                "Sediment trapping efficiency greater than 98% at one or more reservoirs",
                lambda v: v > threshold("high"),
                f"above {threshold('high'):g} %",
            ),
        ),
        "sediment trapping",
    )


@register_check("res_nitrogen_trapping")
def res_nitrogen_trapping(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: nitrogen trapping efficiency below 7 % or above 72 %."""
    return _check(
        project,
        ("name", *_io(_N)),
        _trapping(_N),
        (
            (
                "Nitrogen trapping efficiency less than 7% at one or more reservoirs",
                lambda v: v < threshold("low"),
                f"below {threshold('low'):g} %",
            ),
            (
                "Nitrogen trapping efficiency greater than 72% at one or more reservoirs",
                lambda v: v > threshold("high"),
                f"above {threshold('high'):g} %",
            ),
        ),
        "nitrogen trapping",
    )


@register_check("res_phosphorus_trapping")
def res_phosphorus_trapping(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: phosphorus trapping efficiency below 18 % or above 82 %."""
    return _check(
        project,
        ("name", *_io(_P)),
        _trapping(_P),
        (
            (
                "Phosphorus trapping efficiency less than 18% at one or more reservoirs",
                lambda v: v < threshold("low"),
                f"below {threshold('low'):g} %",
            ),
            (
                "Phosphorus trapping efficiency greater than 82% at one or more reservoirs",
                lambda v: v > threshold("high"),
                f"above {threshold('high'):g} %",
            ),
        ),
        "phosphorus trapping",
    )


@register_check("res_evaporation")
def res_evaporation(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: evaporation below 5 % (text: 2%) or above 50 % (text: 30%) of the stored water."""
    return _check(
        project,
        ("name", "evap", "flo_stor"),
        _loss("evap"),
        (
            (
                "Evaporation losses are less than 2% at one or more reservoirs",
                lambda v: v < threshold("low"),
                f"below {threshold('low'):g} %",
            ),
            (
                "Evaporation losses are more than 30% at one or more reservoirs",
                lambda v: v > threshold("high"),
                f"above {threshold('high'):g} %",
            ),
        ),
        "evap / flo_stor",
    )


@register_check("res_seepage")
def res_seepage(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: seepage above 25 % (text: 10%) of the stored water."""
    return _check(
        project,
        ("name", "seep", "flo_stor"),
        _loss("seep"),
        (
            (
                "Seepage losses are more than 10% at one or more reservoirs",
                lambda v: v > threshold("high"),
                f"above {threshold('high'):g} %",
            ),
        ),
        "seep / flo_stor",
    )
