"""Tests for what the chat knows of the app (``swatplus_studio.assistant.app_context``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.assistant.app_context import render_app_guide, render_project_settings
from swatplus_studio.runner.model_options import OPTIONS, write_model_options

MINIMAL = Path(__file__).parent.parent / "fixtures" / "txtinout_minimal"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    copy = tmp_path / "txtinout_minimal"
    shutil.copytree(MINIMAL, copy)
    return copy


def test_the_guide_offers_the_run_screens_model_options() -> None:
    guide = render_app_guide()
    assert "{{" not in guide
    for option in OPTIONS:
        assert f"**{option.label}**" in guide
        for choice in option.choices:
            assert f"  - {choice.value}: {choice.label}" in guide
    # The carbon question that showed the chat did not know the app: the
    # choice, its note and what the carbon cycle reads are all there.
    assert "  - 2: Century. carb_coefs.cbn is optional" in guide
    assert "Soil carbon model on Century" in guide
    assert "Run SWAT+, step 3" in guide


def test_the_settings_say_what_the_project_has_now(project: Path) -> None:
    settings = render_project_settings(project)
    assert "- Soil carbon model: Static soil carbon (0)" in settings
    assert "- Potential ET: Penman-Monteith (1)" in settings
    assert "What these choices need that the project lacks: nothing." in settings
    assert settings.count("\nPeriod: ") == 1
    assert "Outputs printed (print.prt; every other row is off): " in settings
    write_model_options(project, {"carbon": "2"})
    assert "- Soil carbon model: Century (2)" in render_project_settings(project)


def test_the_settings_name_what_a_choice_lacks(project: Path) -> None:
    bsn = project / "codes.bsn"
    lines = bsn.read_text(encoding="utf-8").splitlines()
    values = lines[2].split()
    values[2] = "3"  # pet read from files, without pet.cli
    lines[2] = " ".join(values)
    bsn.write_text("\n".join(lines) + "\n", encoding="utf-8")
    settings = render_project_settings(project)
    assert "- Potential ET: Read from files (3)" in settings
    assert "Potential ET (Read from files) needs pet.cli." in settings


def test_settings_of_a_folder_without_the_files_say_so(tmp_path: Path) -> None:
    settings = render_project_settings(tmp_path)
    assert "Model options: unknown (the project has no codes.bsn)." in settings
    assert "Period and outputs: unknown" in settings
