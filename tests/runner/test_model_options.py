"""The model options of the Run screen: read and written by position, with what each choice needs."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from swatplus_studio.parser.inputs.time_sim import parse_time_sim
from swatplus_studio.runner.model_options import (
    OPTIONS,
    option_views,
    precipitation_steps,
    read_model_options,
    unmet,
    write_model_options,
)
from swatplus_studio.runner.project_run import read_run_setup, write_run_setup

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))


def _values(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()[2].split()


def _cio(project: Path, label: str) -> list[str]:
    for line in (project / "file.cio").read_text(encoding="utf-8").splitlines():
        if line.split()[:1] == [label]:
            return line.split()[1:]
    raise AssertionError(label)


def test_reads_codes_bsn_by_position(project: Path) -> None:
    values = read_model_options(project)
    assert values["pet"] == "1" and values["carbon"] == "0"
    assert values["qual2e"] == "1"  # the 24th value, which this header calls i_fpwet
    assert values["atmodep"] == "off"
    assert set(values) == {o.key for o in OPTIONS}
    assert not any(o.key.startswith("soft") for o in OPTIONS)  # HMSCal calibrates, not codes.sft


def test_writes_only_what_changed_and_keeps_the_originals(project: Path) -> None:
    before = (project / "codes.bsn").read_text(encoding="utf-8").splitlines()[2]
    write_model_options(project, {"carbon": "2", "nostress": "1", "pet": "1"})
    line = (project / "codes.bsn").read_text(encoding="utf-8").splitlines()[2]
    assert len(line) == len(before)  # same blanks, one-character values
    values = _values(project / "codes.bsn")
    assert (values[13], values[10], values[2]) == ("2", "1", "1")
    assert read_model_options(project)["carbon"] == "2"
    original = project / "swatplus_studio_v1" / "runs" / "simulation" / "original"
    assert _values(original / "codes.bsn")[13] == "0"
    write_model_options(project, {"carbon": "1"})
    assert _values(original / "codes.bsn")[13] == "0"  # the first version stays


def test_deposition_writes_file_cio(project: Path) -> None:
    sft = (project / "codes.sft").read_text(encoding="utf-8")
    (project / "atmodep.cli").write_text(
        "atmodep.cli\nnum_sta timestep mo_init yr_init num\n", "utf-8"
    )
    sta = project / "weather-sta.cli"
    sta.write_text(sta.read_text(encoding="utf-8").replace("null\n", "atm001\n", 1), "utf-8")
    write_model_options(project, {"atmodep": "on"})
    assert _cio(project, "climate")[8] == "atmodep.cli"
    assert read_model_options(project)["atmodep"] == "on"
    write_model_options(project, {"atmodep": "off"})
    assert _cio(project, "climate")[8] == "null"
    assert (project / "codes.sft").read_text(encoding="utf-8") == sft  # never touched


def test_unmet_needs_are_named_and_refused(project: Path) -> None:
    problems = unmet(project, {"atmodep": "on", "pet": "3", "carbon": "2"})
    assert any("atmodep.cli" in p for p in problems)
    assert any("pet.cli" in p for p in problems)
    assert not any("Century" in p for p in problems)  # carb_coefs.cbn is optional
    with pytest.raises(ValueError, match=r"atmodep\.cli"):
        write_model_options(project, {"atmodep": "on"})
    with pytest.raises(ValueError, match="not one of"):
        unmet(project, {"carbon": "7"})
    assert unmet(project, {"gampt": "1"}) == []  # no step given: not checked
    assert "sub-daily" in unmet(project, {"gampt": "1"}, step=0)[0]


def test_a_sub_daily_step_needs_sub_daily_precipitation(project: Path) -> None:
    (project / "sta001.pcp").write_text(
        "sta001.pcp\nnbyr tstep lat lon elev\n2 0 -30 -55 100\n2000 1 0.0\n", "utf-8"
    )
    assert precipitation_steps(project) == {"sta001.pcp": 0}
    assert "sta001.pcp" in unmet(project, {}, step=24)[0]
    assert unmet(project, {}, step=0) == []


def test_the_views_say_which_needs_the_project_meets(project: Path) -> None:
    views = {v["key"]: v for v in option_views(project)}
    deposition = {c["value"]: c for c in views["atmodep"]["choices"]}  # type: ignore[union-attr]
    assert [n["met"] for n in deposition["on"]["needs"]] == [False, False]
    pet = {c["value"]: c for c in views["pet"]["choices"]}  # type: ignore[union-attr]
    assert [n["met"] for n in pet["3"]["needs"]] == [
        False,
        False,
    ]  # no pet.cli, no station names one


def test_the_time_step_is_read_and_written(project: Path) -> None:
    setup = read_run_setup(project)
    assert setup.step == 0
    write_run_setup(project, setup.model_copy(update={"step": 24}))
    assert parse_time_sim(project / "time.sim").step == 24
    assert read_run_setup(project).step == 24
    with pytest.raises(ValueError, match="time step"):
        write_run_setup(project, setup.model_copy(update={"step": 2000}))


def test_the_run_writes_the_options_or_says_what_is_missing(project: Path, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    import swatplus_studio.api.server as server
    from tests.runner.test_project_run import _DAYS, _fake_swat

    client = TestClient(server.create_app(project))
    setup = client.get("/api/run").json()
    assert setup["step"] == 0
    keys = [o["key"] for o in setup["modelOptions"]]
    assert keys[:2] == ["gampt", "pet"] and keys[-1] == "atmodep"
    exe = _fake_swat(tmp_path / "bin", [*_DAYS, " Execution successfully completed "])
    body = {
        "executable": str(exe),
        "start": "2000-01-01",
        "end": "2001-12-31",
        "warmupYears": 1,
        "outputs": setup["outputs"],
        "options": setup["options"],
        "modelOptions": {"atmodep": "on"},
    }
    refused = client.post("/api/run", json=body)
    assert refused.status_code == 422 and "atmodep.cli" in refused.json()["detail"]
    assert read_model_options(project)["atmodep"] == "off"  # nothing written
    green = client.post("/api/run", json=body | {"modelOptions": {"gampt": "1"}})
    assert green.status_code == 422 and "sub-daily" in green.json()["detail"]
    started = client.post("/api/run", json=body | {"modelOptions": {"carbon": "2"}, "step": 0})
    assert started.status_code == 202, started.text
    assert read_model_options(project)["carbon"] == "2"
