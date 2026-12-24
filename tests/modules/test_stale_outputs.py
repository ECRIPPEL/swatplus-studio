"""Outputs left by an earlier run are listed in the parser notes."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from rich.console import Console

from swatplus_studio.modules.setup_check import (
    SetupCheckResult,
    render_setup_check_result,
    stale_output_files,
)
from swatplus_studio.parser.txtinout import TxtInOutProject
from swatplus_studio.prompts import ProjectSummary

MINIMAL = Path(__file__).parent.parent / "fixtures" / "txtinout_minimal"


def test_unlisted_frames_are_reported_and_rendered() -> None:
    project = TxtInOutProject.read(MINIMAL)
    assert stale_output_files(project) == ()  # the fixture has no files_out.out
    stale = pd.DataFrame({"year": [1980]})
    stale.attrs["listed_in_files_out"] = False
    outputs = project.outputs.model_copy(update={"basin_crop_yld_yr": stale})
    project = project.model_copy(update={"outputs": outputs})
    assert stale_output_files(project) == ("basin_crop_yld_yr.txt",)

    result = SetupCheckResult(
        project_path=MINIMAL,
        summary=ProjectSummary(),
        findings=(),
        response=None,
        duration_ms=0,
        stale_outputs=stale_output_files(project),
    )
    console = Console(record=True, width=200)
    render_setup_check_result(result, console)
    text = console.export_text()
    assert "Outputs from an earlier run" in text
    assert "basin_crop_yld_yr.txt" in text
