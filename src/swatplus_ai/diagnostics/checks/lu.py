"""Post-run ``lu.*`` checks: plants and runoff by land use.

The rules other than ``lu.lai_curve`` port the Land use summary section
of the SWAT+ Editor model check; see the comment above them.

``lu.lai_curve`` reports, for every land use, the mean LAI of each
calendar month over the printed years (:func:`swatplus_ai.metrics.vegetation.lai_curves`):
the growth and senescence curve the modeler reads to judge whether the
simulated plant growth makes physical sense, next to the plants'
potential and dormant LAI from ``plants.plt``. It is a report, with no
threshold. Without ``hru_pw`` monthly or daily outputs it says how to
print them.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from swatplus_ai.diagnostics.registry import CheckResult, register_check

if TYPE_CHECKING:
    import pandas as pd

    from swatplus_ai.metrics.vegetation import LandUse
    from swatplus_ai.parser.txtinout import TxtInOutProject

_MONTHS = tuple(calendar.month_abbr[m] for m in range(1, 13))


def _plants(land_use: LandUse) -> str:
    if not land_use.plants:
        community = land_use.community or "none"
        return f"Plant community {community}: no plants.plt parameters found."
    plants = "; ".join(
        f"{p.name} ({p.plnt_typ}, lai_pot {p.lai_pot:g}, lai_min {p.lai_min:g})"
        for p in land_use.plants
    )
    return f"Plants of {land_use.community}: {plants}."


def _curve(seasonal: pd.DataFrame) -> str:
    by_month = dict(zip(seasonal["month"], seasonal["lai"], strict=True))
    values = ", ".join(f"{_MONTHS[m - 1]} {by_month[m]:.2f}" for m in range(1, 13) if m in by_month)
    high = seasonal.loc[seasonal["lai"].idxmax()]
    low = seasonal.loc[seasonal["lai"].idxmin()]
    return (
        f"{values}; highest {high['lai']:.2f} in {_MONTHS[int(high['month']) - 1]}, lowest "
        f"{low['lai']:.2f} in {_MONTHS[int(low['month']) - 1]}"
    )


def _has_outputs(project: TxtInOutProject) -> bool:
    outputs = project.outputs
    names = set(type(outputs).model_fields) - {"folder", "errors"}
    return any(getattr(outputs, name) is not None for name in names)


@register_check("lu_lai_curve")
def lu_lai_curve(project: TxtInOutProject) -> list[CheckResult]:
    """One info result per land use: its mean LAI by calendar month and its plants."""
    from swatplus_ai.metrics.vegetation import lai_curves

    curves = lai_curves(project)
    if curves is None:
        if not _has_outputs(project):  # nothing ran yet: nothing to say about its prints
            return []
        return [
            CheckResult(
                location="print.prt",
                evidence={
                    "summary": (
                        "No hru_pw monthly or daily output in this run, so the LAI growth and "
                        "senescence curves by land use cannot be drawn; the print.prt hru_pw "
                        "monthly flag writes hru_pw_mon.txt."
                    )
                },
            )
        ]
    stale = (
        f" {curves.source}.txt is not listed in files_out.out, so it may come from an earlier run."
        if curves.listed_in_files_out is False
        else ""
    )
    results = []
    for land_use in curves.land_uses:
        seasonal = curves.seasonal[curves.seasonal["land_use"] == land_use.name]
        monthly = curves.monthly[curves.monthly["land_use"] == land_use.name]
        if seasonal.empty:
            continue
        years = sorted(monthly["date"].dt.year.unique())
        span = f"{years[0]}-{years[-1]}" if len(years) > 1 else f"{years[0]}"
        summary = (
            f"{land_use.name} ({len(land_use.hrus)} HRUs, {land_use.area_ha:,.0f} ha): mean LAI "
            f"by month from {curves.source} over {span} ({len(monthly)} months): "
            f"{_curve(seasonal)}. {_plants(land_use)}{stale}"
        )
        results.append(
            CheckResult(
                location=f"{curves.source}.txt:{land_use.name}",
                evidence={"summary": summary, "land_use": land_use.name},
            )
        )
    return results


# ---- SWAT+ Editor check, Land use summary section (get_landuse) ----
#
# A port of get_landuse() in the Editor's src/api/actions/get_swatplus_check.py
# (swatplus-editor commit c234440344e4bf2072bccb536a666d7cc111584b, the
# commit the wb.* rules port). Per land use (the hru-data.hru lu_mgt name
# without "_lum"), the HRU values of hru_wb_aa (cn, irr, precip, surq_cont,
# et), hru_ls_aa (sedyld, surqno3, sedorgn) and hru_pw_aa (bioms and yield,
# shown in t/ha) are weighted by the hru.con area. The warning texts are
# the Editor's, verbatim, followed by the numbers and the threshold the
# code compares with. Where the two differ the text is kept: the low ET
# check compares et / precip with 0.31 although its text names irrigation
# + precipitation, and the area check compares the land use's area with
# 0.05 ha under the text "less than 5 hectares". The Editor pairs HRU rows
# by their order; here they are matched by name, and the HRU-level curve
# number warnings list at most 20 HRUs and count the rest.

_WB_COLUMNS = ("cn", "irr", "precip", "surq_cont", "et")
_LS_COLUMNS = ("sedyld", "surqno3", "sedorgn")
_PW_COLUMNS = ("bioms", "yield")
_MAX_HRUS_LISTED = 20

_LU_CN_HIGH, _LU_CN_LOW = 95.0, 35.0
_HRU_CN_HIGH, _HRU_CN_LOW = 98.0, 35.0
_ET_LOW, _ET_HIGH = 0.31, 0.98
_SURQ_HIGH, _SURQ_LOW = 0.5, 0.01
_SURQ_CN_SLOPE, _SURQ_CN_INTERCEPT, _WYLD_FRACTION = 0.0129, 0.2857, 0.26
_EXPECTED_HIGH, _EXPECTED_LOW = 1.5, 0.5
_NO3_HIGH = 80.0
_BIOMASS_HIGH, _BIOMASS_LOW = 50.0, 1.0
_AREA_LOW = 0.05
_PRECIP_HIGH, _PRECIP_LOW = 3400.0, 65.0

_MSG_LOOKUP = (
    "Could not successfully lookup landuse name for {}. SWAT+ Check expects landuse.lum names "
    'in the format of "[cropname]_lum".'
)


def _land_use_rows(project: TxtInOutProject) -> tuple[pd.DataFrame, list[str]] | CheckResult:
    """One row per land use with the Editor's area-weighted values, and the HRUs not found."""
    from swatplus_ai.metrics.vegetation import land_uses

    tables = {}
    for output, columns in (
        ("hru_wb_aa", _WB_COLUMNS),
        ("hru_ls_aa", _LS_COLUMNS),
        ("hru_pw_aa", _PW_COLUMNS),
    ):
        df = getattr(project.outputs, output)
        assert df is not None  # rule.requires gates on the three outputs
        missing = [c for c in ("name", *columns) if c not in df.columns]
        if missing:
            return _lu_skip(
                f"rule requires {missing!r} in {output}.txt, not present in this run, skipping"
            )
        tables[output] = df[["name", *columns]]
    wb = tables["hru_wb_aa"]
    frame = wb.merge(tables["hru_ls_aa"], on="name").merge(tables["hru_pw_aa"], on="name")
    if not len(frame) == len(wb) == len(tables["hru_ls_aa"]) == len(tables["hru_pw_aa"]):
        return _lu_skip(
            "hru_wb_aa, hru_ls_aa and hru_pw_aa do not list the same HRUs, so the land-use "
            "summary cannot pair them, skipping"
        )
    assert project.hru_con is not None
    areas = {row.name: row.area for row in project.hru_con.rows}
    use_of = {hru: lu.name for lu in land_uses(project) for hru in lu.hrus}
    lost = [str(n) for n in frame["name"] if n not in use_of]
    frame = frame.assign(
        land_use=[use_of.get(n, f"{n} landuse") for n in frame["name"]],
        area=[areas.get(n, 0.0) if n in use_of else 0.0 for n in frame["name"]],
    )
    values = [*_WB_COLUMNS, *_LS_COLUMNS, *_PW_COLUMNS]
    weighted = frame[values].mul(frame["area"], axis=0)
    weighted = weighted.assign(land_use=frame["land_use"], area=frame["area"], hrus=1)
    rows = weighted.groupby("land_use", sort=False).sum()
    positive = rows["area"] > 0
    rows.loc[positive, values] = rows.loc[positive, values].div(rows.loc[positive, "area"], axis=0)
    rows.loc[positive, list(_PW_COLUMNS)] = rows.loc[positive, list(_PW_COLUMNS)] / 1000
    return rows.sort_values("area", ascending=False).reset_index(), lost


def _lu_skip(reason: str) -> CheckResult:
    return CheckResult(location="hru_wb_aa.txt", severity="info", evidence={"reason": reason})


def _lu_warning(row: Any, text: str, detail: str, **evidence: Any) -> CheckResult:
    land_use = str(row["land_use"])
    where = f"{int(row['hrus'])} HRUs, {row['area']:,.2f} ha"
    return CheckResult(
        location=f"hru_wb_aa.txt:{land_use}",
        evidence={
            "reason": f"{text} (land use {land_use!r}, {where}: {detail})",
            "editor_message": text,
            "land_use": land_use,
            **{k: round(v, 4) if isinstance(v, float) else v for k, v in evidence.items()},
        },
    )


def _per_land_use(
    project: TxtInOutProject, test: Callable[[Any], CheckResult | None]
) -> list[CheckResult]:
    summary = _land_use_rows(project)
    if isinstance(summary, CheckResult):
        return [summary]
    rows, _lost = summary
    return [result for _, row in rows.iterrows() if (result := test(row)) is not None]


def _low_high(
    row: Any,
    value: float,
    *,
    low: float,
    high: float,
    low_text: str,
    high_text: str,
    detail: str,
    **evidence: Any,
) -> CheckResult | None:
    """The Editor's ``if value > high ... elif value < low`` pair; ``detail`` takes the limit."""
    if value > high:
        return _lu_warning(row, high_text, detail.format(f"above {high:g}"), **evidence)
    if value < low:
        return _lu_warning(row, low_text, detail.format(f"below {low:g}"), **evidence)
    return None


@register_check("lu_name_lookup")
def lu_name_lookup(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: an HRU of the outputs whose land use cannot be looked up."""
    summary = _land_use_rows(project)
    if isinstance(summary, CheckResult):
        return [summary]
    return [
        CheckResult(
            location=f"hru_wb_aa.txt:{name}",
            evidence={"reason": _MSG_LOOKUP.format(name), "name": name},
        )
        for name in summary[1]
    ]


@register_check("lu_cn")
def lu_cn(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: a land use's curve number above 95 or below 35."""

    def test(row: Any) -> CheckResult | None:
        k = row["land_use"]
        return _low_high(
            row,
            row["cn"],
            low=_LU_CN_LOW,
            high=_LU_CN_HIGH,
            low_text=f"{k} curve number may be too low",
            high_text=f"{k} curve number may be too high",
            detail=f"cn = {row['cn']:.1f}, {{}}",
            cn=row["cn"],
        )

    return _per_land_use(project, test)


@register_check("lu_et_ratio")
def lu_et_ratio(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: ET below 31 % of precipitation or above 98 % of irrigation + precipitation."""

    def test(row: Any) -> CheckResult | None:
        k, et, prec, irr = row["land_use"], row["et"], row["precip"], row["irr"]
        if prec == 0:
            return None
        amounts = f"et {et:.1f}, precip {prec:.1f}, irr {irr:.1f} mm"
        if et / prec < _ET_LOW:
            return _lu_warning(
                row,
                f"{k} ET less than 31% of irrigation water + precipitation",
                f"et / precip = {et / prec:.3f}, below {_ET_LOW:g}; {amounts}",
                ratio=et / prec,
            )
        if prec + irr != 0 and et / (prec + irr) > _ET_HIGH:
            return _lu_warning(
                row,
                f"{k} ET more than 98% of irrigation water + precipitation",
                f"et / (precip + irr) = {et / (prec + irr):.3f}, above {_ET_HIGH:g}; {amounts}",
                ratio=et / (prec + irr),
            )
        return None

    return _per_land_use(project, test)


@register_check("lu_surq_ratio")
def lu_surq_ratio(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: surface runoff above half or below 1 % of precipitation."""

    def test(row: Any) -> CheckResult | None:
        k, surq, prec = row["land_use"], row["surq_cont"], row["precip"]
        if prec == 0:
            return None
        ratio = surq / prec
        return _low_high(
            row,
            ratio,
            low=_SURQ_LOW,
            high=_SURQ_HIGH,
            low_text=f"{k} less than 1% of precipitation in runoff",
            high_text=f"{k} more than 1/2 precipitation is runoff",
            detail=f"surq_cont / precip = {ratio:.3f}, {{}}; surq_cont {surq:.1f}, "
            f"precip {prec:.1f} mm",
            ratio=ratio,
        )

    return _per_land_use(project, test)


@register_check("lu_surq_vs_cn")
def lu_surq_vs_cn(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: surface runoff above 1.5 or below 0.5 times the CN-based expectation."""

    def test(row: Any) -> CheckResult | None:
        k, surq, prec, cn = row["land_use"], row["surq_cont"], row["precip"], row["cn"]
        expected = (_SURQ_CN_SLOPE * cn - _SURQ_CN_INTERCEPT) * _WYLD_FRACTION * prec
        if expected == 0:
            return None
        ratio = surq / expected
        return _low_high(
            row,
            ratio,
            low=_EXPECTED_LOW,
            high=_EXPECTED_HIGH,
            low_text=f"{k} surface runoff may be too low",
            high_text=f"{k} surface runoff may be excessive",
            detail=f"surq_cont / expected = {ratio:.3f}, {{}}; surq_cont {surq:.1f} mm, "
            f"expected (0.0129 x cn {cn:.1f} - 0.2857) x 0.26 x precip {prec:.1f} = "
            f"{expected:.1f} mm",
            ratio=ratio,
        )

    return _per_land_use(project, test)


@register_check("lu_no3_yield")
def lu_no3_yield(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: nitrate in surface runoff above 80 kg/ha."""

    def test(row: Any) -> CheckResult | None:
        k, no3 = row["land_use"], row["surqno3"]
        if no3 <= _NO3_HIGH:
            return None
        return _lu_warning(
            row,
            f"{k} nitrate yield may be too high {no3:.2f} kg/ha",
            f"surqno3 above {_NO3_HIGH:g}",
            no3=no3,
        )

    return _per_land_use(project, test)


@register_check("lu_biomass")
def lu_biomass(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: biomass above 50 or below 1 t/ha."""

    def test(row: Any) -> CheckResult | None:
        k, biom = row["land_use"], row["bioms"]
        return _low_high(
            row,
            biom,
            low=_BIOMASS_LOW,
            high=_BIOMASS_HIGH,
            low_text=f"{k} biomass may be too low {biom:.2f} t/ha",
            high_text=f"{k} biomass may be too high {biom:.2f} t/ha",
            detail="bioms {} t/ha",
            bioms=biom,
        )

    return _per_land_use(project, test)


@register_check("lu_area")
def lu_area(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: a land use whose HRUs add up to less than 0.05 ha (text: 5 hectares)."""

    def test(row: Any) -> CheckResult | None:
        k, area = row["land_use"], row["area"]
        if area >= _AREA_LOW:
            return None
        return _lu_warning(
            row,
            f"{k} HRU area is less than 5 hectares, is this necessary?",
            f"area = {area:.4f} ha, below {_AREA_LOW:g}",
            area=area,
        )

    return _per_land_use(project, test)


@register_check("lu_precip")
def lu_precip(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: a land use's precipitation above 3400 or below 65 mm per year."""

    def test(row: Any) -> CheckResult | None:
        k, prec = row["land_use"], row["precip"]
        return _low_high(
            row,
            prec,
            low=_PRECIP_LOW,
            high=_PRECIP_HIGH,
            low_text=f"{k} precipitation less than 65mm/yr",
            high_text=f"{k} precipitation greater than 3400mm/yr",
            detail=f"precip = {prec:.1f} mm, {{}}",
            precip=prec,
        )

    return _per_land_use(project, test)


@register_check("lu_hru_cn")
def lu_hru_cn(project: TxtInOutProject) -> list[CheckResult]:
    """Editor: the HRUs whose curve number is above 98 or below 35."""
    wb = project.outputs.hru_wb_aa
    assert wb is not None  # rule.requires gates on outputs.hru_wb_aa
    if "cn" not in wb.columns or "name" not in wb.columns:
        return [_lu_skip("rule requires 'name' and 'cn' in hru_wb_aa.txt, skipping")]
    results = []
    for text, chosen, limit in (
        (
            "Curve number may be too high (>98) for the following HRUs: {}",
            wb[wb["cn"] > _HRU_CN_HIGH],
            f"above {_HRU_CN_HIGH:g}",
        ),
        (
            "Curve number may be too low (<35) for the following HRUs: {}",
            wb[wb["cn"] < _HRU_CN_LOW],
            f"below {_HRU_CN_LOW:g}",
        ),
    ):
        if chosen.empty:
            continue
        names = [str(n) for n in chosen["name"]]
        more = len(names) - _MAX_HRUS_LISTED
        listed = ", ".join(names[:_MAX_HRUS_LISTED]) + (f" and {more} more" if more > 0 else "")
        message = text.format(listed)
        results.append(
            CheckResult(
                location="hru_wb_aa.txt",
                evidence={
                    "reason": f"{message} ({len(names)} HRUs with cn {limit})",
                    "editor_message": message,
                    "hrus": len(names),
                },
            )
        )
    return results
