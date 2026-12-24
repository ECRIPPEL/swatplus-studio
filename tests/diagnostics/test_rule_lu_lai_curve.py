"""Tests for the LAI growth and senescence curves by land use (``lu.lai_curve``).

The minimal fixture has two HRUs, ``hru00001`` (``frse_lum``) and
``hru00002`` (``corn_lum``); the tests write ``hru_pw_mon.txt`` or
``hru_pw_day.txt`` next to a copy of it, in the layout ``hru_output.f90``
writes (format 101: seven identifiers, 25 values, ``plant_cov``,
``mgt_ops``).
"""

from __future__ import annotations

import calendar
import shutil
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest

from swatplus_studio.diagnostics import DiagnosticEngine, Finding
from swatplus_studio.metrics.vegetation import lai_curves, land_uses
from swatplus_studio.parser.inputs.plants_plt import PlantsPlt, PlantsPltRow
from swatplus_studio.parser.outputs.hru_pw_aa import COLUMNS
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
TITLE = " TestBasin                 SWAT+ 2026-01-16        MODULAR Rev 2026.61.0.2.61"
HRUS = ((1, "hru00001"), (2, "hru00002"))
VALUES = COLUMNS[7:]  # the 25 values after the identifiers

Lai = Callable[[str, date], float]


def _forest(name: str, day: date) -> float:
    return 3.0 if name == "hru00001" else 0.5 + day.month / 4  # corn rises through the year


def _write(folder: Path, file: str, days: list[date], lai: Lai) -> None:
    header = " ".join(COLUMNS) + " plant_cov mgt_ops"
    lines = [TITLE, header, " ".join("x" for _ in VALUES)]
    for day in days:
        jday = day.timetuple().tm_yday
        for unit, name in HRUS:
            values = [lai(name, day) if column == "lai" else 0.0 for column in VALUES]
            numbers = " ".join(f"{v:12.3f}" for v in values)
            lines.append(
                f"{jday:6d}{day.month:6d}{day.day:6d}{day.year:6d}{unit:8d}{unit:8d}  "
                f"{name:<16s}{numbers}   frse_comm        null"
            )
    (folder / file).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _month_ends(years: tuple[int, ...]) -> list[date]:
    return [date(y, m, calendar.monthrange(y, m)[1]) for y in years for m in range(1, 13)]


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))


def _lai_findings(project: TxtInOutProject) -> list[Finding]:
    engine = DiagnosticEngine.from_builtin_rules()
    return [f for f in engine.run(project, stage="evaluation") if f.rule_ref == "lu.lai_curve"]


def test_land_uses_group_hrus_by_lu_mgt(project_dir: Path) -> None:
    uses = {lu.name: lu for lu in land_uses(TxtInOutProject.read(project_dir))}
    assert set(uses) == {"frse", "corn"}
    assert uses["frse"].hrus == ("hru00001",)
    assert uses["frse"].area_ha == pytest.approx(8539.81964)
    assert uses["frse"].community == "frse_comm"
    assert uses["corn"].community == "corn_comm"


def test_monthly_curves_are_area_weighted_by_land_use(project_dir: Path) -> None:
    _write(project_dir, "hru_pw_mon.txt", _month_ends((2001, 2002)), _forest)
    curves = lai_curves(TxtInOutProject.read(project_dir))
    assert curves is not None
    assert curves.source == "hru_pw_mon"
    corn = curves.seasonal[curves.seasonal["land_use"] == "corn"].set_index("month")
    assert corn.loc[1, "lai"] == pytest.approx(0.75)
    assert corn.loc[12, "lai"] == pytest.approx(3.5)
    assert (corn["years"] == 2).all()
    forest = curves.monthly[curves.monthly["land_use"] == "frse"]
    assert len(forest) == 24 and forest["lai"].eq(3.0).all()


def test_daily_outputs_are_averaged_by_month(project_dir: Path) -> None:
    start = date(2001, 1, 1)
    days = [start + timedelta(days=i) for i in range(59)]  # January and February

    def by_day(name: str, day: date) -> float:
        return float(day.day) if name == "hru00002" else 3.0

    _write(project_dir, "hru_pw_day.txt", days, by_day)
    curves = lai_curves(TxtInOutProject.read(project_dir))
    assert curves is not None and curves.source == "hru_pw_day"
    corn = curves.monthly[curves.monthly["land_use"] == "corn"].reset_index(drop=True)
    assert corn["date"].dt.day.tolist() == [31, 28]  # dated at the month's last day
    assert corn["lai"].tolist() == pytest.approx([16.0, 14.5])


def test_the_rule_reports_each_land_use_curve(project_dir: Path) -> None:
    _write(project_dir, "hru_pw_mon.txt", _month_ends((2001, 2002)), _forest)
    findings = {f.evidence["land_use"]: f for f in _lai_findings(TxtInOutProject.read(project_dir))}
    assert set(findings) == {"frse", "corn"}
    corn = findings["corn"]
    assert corn.severity == "info"
    assert "mean LAI by month from hru_pw_mon over 2001-2002 (24 months)" in corn.message
    assert "Jan 0.75, Feb 1.00" in corn.message and "Dec 3.50" in corn.message
    assert "highest 3.50 in Dec, lowest 0.75 in Jan" in corn.message
    assert "Plant community corn_comm: no plants.plt parameters found." in corn.message


def test_the_rule_names_the_plants_and_their_lai_parameters(project_dir: Path) -> None:
    _write(project_dir, "hru_pw_mon.txt", _month_ends((2001,)), _forest)
    project = TxtInOutProject.read(project_dir)
    plants = PlantsPlt(
        source_path=project_dir / "plants.plt",
        title="plants.plt",
        rows=(
            PlantsPltRow(
                name="frse",
                plnt_typ="perennial",
                days_mat=0.0,
                harv_idx=0.05,
                lai_pot=5.0,
                lai_min=0.75,
            ),
        ),
    )
    findings = _lai_findings(project.model_copy(update={"plants_plt": plants}))
    forest = next(f for f in findings if f.evidence["land_use"] == "frse")
    assert "Plants of frse_comm: frse (perennial, lai_pot 5, lai_min 0.75)." in forest.message


def test_without_hru_pw_outputs_the_rule_says_how_to_print_them(project_dir: Path) -> None:
    findings = _lai_findings(TxtInOutProject.read(project_dir))
    assert len(findings) == 1
    assert findings[0].location == "print.prt"
    assert "hru_pw monthly flag" in findings[0].message
