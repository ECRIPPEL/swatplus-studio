"""Post-run ``instream.*`` checks: the SWAT+ Editor check, In-stream processes section.

A port of ``get_instream()`` in the Editor's ``src/api/actions/get_swatplus_check.py``
(swatplus-editor commit ``c234440344e4bf2072bccb536a666d7cc111584b``,
the commit the ``wb.*`` rules port). It compares the basin's channels
(``basin_sd_cha_aa``, in tons and kg) with the land:

* sediment: the in-stream change ``sed_out - sed_in`` against the upland
  sediment yield, ``basin_ls_aa`` ``sedyld`` (t/ha) times the routing
  units' area (``rout_unit.con``, ha). A gain is a share of upland +
  in-stream sediment (channel erosion), a loss a share of the upland
  sediment (deposition);
* nitrogen (``no3 + nh3 + no2`` and ``orgn``) and phosphorus (``solp`` and
  ``sedp``): the in-stream change against the basin load leaving the
  outlet plus the inlet and point-source load, as the point-source
  section computes them (:func:`~swatplus_studio.diagnostics.checks.psrc.point_source_loads`).

The warning texts and thresholds are the Editor's, verbatim, followed by
the numbers. Deviations, both limited to what the Editor's numbers do not
define: without upland sediment the sediment shares are not reported;
and the "very little modification" test looks at the share that applies
(erosion when the channels gain sediment, deposition when they lose it),
where the Editor tests both and one of them is always 0.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from swatplus_studio.diagnostics.checks.psrc import point_source_loads
from swatplus_studio.diagnostics.registry import CheckResult, register_check, threshold

if TYPE_CHECKING:
    from swatplus_studio.parser.txtinout import TxtInOutProject


def _row(project: TxtInOutProject, output: str) -> Any | None:
    frame = getattr(project.outputs, output)
    return None if frame is None or frame.empty else frame.iloc[0]


def _skip(reason: str) -> CheckResult:
    return CheckResult(location="basin_sd_cha_aa.txt", severity="info", evidence={"reason": reason})


def _warning(text: str, detail: str, **evidence: Any) -> CheckResult:
    return CheckResult(
        location="basin_sd_cha_aa.txt",
        evidence={"reason": f"{text} ({detail})", "editor_message": text, **evidence},
    )


def _missing(row: Any, columns: tuple[str, ...]) -> list[str]:
    return [c for c in columns if c not in row or row[c] != row[c]]


@register_check("instream_sediment")
def instream_sediment(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: sediment mostly from the channels, mostly deposited, or hardly changed by them."""
    cha, ls = _row(project, "basin_sd_cha_aa"), _row(project, "basin_ls_aa")
    if cha is None or ls is None:
        return []
    missing = _missing(cha, ("sed_in", "sed_out")) + _missing(ls, ("sedyld",))
    if missing:
        return [_skip(f"rule requires {missing!r}, not present in this run, skipping")]
    assert project.rout_unit_con is not None  # rule.requires gates on it
    area = sum(r.area for r in project.rout_unit_con.rows)
    change = float(cha["sed_out"]) - float(cha["sed_in"])
    upland = float(ls["sedyld"]) * area
    if upland <= 0:
        return []
    numbers = (
        f"channels sed_in {float(cha['sed_in']):.4g}, sed_out {float(cha['sed_out']):.4g} t; "
        f"upland sediment {float(ls['sedyld']):.3g} t/ha x {area:,.0f} ha = {upland:.4g} t"
    )
    results = []
    if change > 0:
        share = change / (upland + change) * 100
        if share > threshold("erosion_high"):
            results.append(
                _warning(
                    "More than 50% of sediment is from instream processes",
                    f"channel erosion {share:.1f} % of upland + in-stream sediment, above 50; {numbers}",
                    share=round(share, 2),
                )
            )
    else:
        share = -change / upland * 100
        if share > threshold("deposition_high"):
            results.append(
                _warning(
                    "More than 95% of sediment is deposited instream",
                    f"deposition {share:.1f} % of the upland sediment, above 95; {numbers}",
                    share=round(share, 2),
                )
            )
    if share == 0:
        results.append(
            _warning("No in-stream sediment modification; this is unusual", numbers, share=0.0)
        )
    elif -threshold("change_low") < share < threshold("change_low"):
        kind = "erosion" if change > 0 else "deposition"
        results.append(
            _warning(
                "Very little in-stream sediment modification (< +-2%); this is unusual",
                f"{kind} {share:.2f} %; {numbers}",
                share=round(share, 4),
            )
        )
    return results


def _nutrient(
    project: TxtInOutProject,
    kind: str,
    mineral: tuple[str, ...],
    organic: str,
    loss_text: str,
    gain_text: str,
) -> CheckResult | None:
    cha = _row(project, "basin_sd_cha_aa")
    if cha is None:
        return None
    columns = tuple(f"{c}_{d}" for c in (*mineral, organic) for d in ("in", "out"))
    missing = _missing(cha, columns)
    if missing:
        return _skip(f"rule requires {missing!r} in basin_sd_cha_aa.txt, skipping")
    mineral_change = sum(float(cha[f"{c}_out"]) - float(cha[f"{c}_in"]) for c in mineral)
    organic_change = float(cha[f"{organic}_out"]) - float(cha[f"{organic}_in"])
    loads = point_source_loads(project)
    load = loads.basin[kind] + loads.inlets[kind]
    if load == 0:
        return None
    ratio = (mineral_change + organic_change) / load * 100
    if ratio < threshold("low"):
        text, limit = loss_text, f"below {threshold('low'):g} %"
    elif ratio > threshold("high"):
        text, limit = gain_text, f"above {threshold('high'):g} %"
    else:
        return None
    where = f" at {loads.outlet}" if loads.outlet else ""
    return _warning(
        text,
        f"in-stream change {mineral_change + organic_change:.4g} kg (mineral {mineral_change:.4g}, "
        f"organic {organic_change:.4g}) = {ratio:.1f} % of the basin outflow{where} plus inlets "
        f"({load:.4g} kg), {limit}",
        ratio=round(ratio, 2),
    )


@register_check("instream_nitrogen")
def instream_nitrogen(project: TxtInOutProject) -> CheckResult | None:
    """Editor: the channels lose more than 50 % or gain more than 10 % of the nitrogen load."""
    return _nutrient(
        project,
        "nitrogen",
        ("no3", "nh3", "no2"),
        "orgn",
        "Excessive in-stream nitrogen modification (loss)",
        "Excessive in-stream nitrogen modification (gain)",
    )


@register_check("instream_phosphorus")
def instream_phosphorus(project: TxtInOutProject) -> CheckResult | None:
    """Editor: the channels lose more than 50 % or gain more than 10 % of the phosphorus load."""
    return _nutrient(
        project,
        "phosphorus",
        ("solp",),
        "sedp",
        "Excessive in-stream phosphorus modification (loss)",
        "Excessive in-stream phosphorus modification (gain)",
    )
