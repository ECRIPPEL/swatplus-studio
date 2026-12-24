"""``mgt.harvest_zero_yield`` without the management log: from the yearly crop yields.

The rule merges the former ``crop.harvest_zero_yield``: with ``mgt_out.txt`` it
gives the cause of each empty harvest (``test_rule_mgt.py``); without it, it
reads ``basin_crop_yld_yr.txt`` and says how to get the cause.
"""

from __future__ import annotations

import pandas as pd

from swatplus_studio.diagnostics import DiagnosticEngine
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.parser.txtinout import TxtInOutProject

RULE = "mgt.harvest_zero_yield"


def _with_yields(
    project: TxtInOutProject, rows: list[tuple[int, str, float, float]], listed: bool | None
) -> TxtInOutProject:
    frame = pd.DataFrame(
        [
            (year, n, plant, area, yld, yld / area if area else 0.0)
            for n, (year, plant, area, yld) in enumerate(rows)
        ],
        columns=["year", "plant_no", "plant_name", "harv_area_ha", "yield_t", "yield_t_ha"],
    )
    frame.attrs["listed_in_files_out"] = listed
    outputs = project.outputs.model_copy(update={"basin_crop_yld_yr": frame})
    return project.model_copy(update={"outputs": outputs})


def _findings(project: TxtInOutProject) -> list[Finding]:
    found = DiagnosticEngine.from_builtin_rules().run(project, stage="evaluation")
    return [f for f in found if f.rule_ref == RULE]


def test_rule_is_skipped_without_the_file(clean_setup_project: TxtInOutProject) -> None:
    assert clean_setup_project.outputs.basin_crop_yld_yr is None
    assert _findings(clean_setup_project) == []


def test_harvests_with_zero_yield_are_reported_per_plant(
    clean_setup_project: TxtInOutProject,
) -> None:
    project = _with_yields(
        clean_setup_project,
        [
            (1980, "frse", 0.0, 0.0),  # never harvested: not a finding
            (1980, "corn", 100.0, 700.0),
            (1981, "corn", 100.0, 650.0),
            (1980, "wwht", 50.0, 0.0),
            (1981, "wwht", 50.0, 0.0),
            (1980, "soyb", 80.0, 0.0),
            (1981, "soyb", 80.0, 200.0),
        ],
        listed=True,
    )
    found = _findings(project)
    assert [f.evidence["plant"] for f in found] == ["wwht", "soyb"]
    wheat, soy = found
    assert wheat.severity == "warning"
    assert wheat.message.startswith(
        "wwht was harvested in 2 of its 2 harvest years (1980-1981, 100 ha summed over"
    )
    assert "files_out.out" not in wheat.message
    assert "print the management log (mgtout in print.prt)" in wheat.message
    assert (soy.evidence["years_zero"], soy.evidence["span"]) == (1, "1980")
    assert any(s.endswith("mgt_sched.f90#L289-L294") for s in soy.sources)


def test_a_file_from_an_earlier_run_is_said_so(clean_setup_project: TxtInOutProject) -> None:
    project = _with_yields(clean_setup_project, [(1980, "onio", 10.0, 0.0)], listed=False)
    (finding,) = _findings(project)
    assert finding.message.endswith(
        "basin_crop_yld_yr.txt is not listed in files_out.out, so it may come"
        " from an earlier run than the other outputs."
    )
