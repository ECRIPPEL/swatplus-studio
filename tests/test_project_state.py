"""Where per-project state lives (``<TxtInOut>/swatplus_studio_v1``): :mod:`swatplus_studio.project_state`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from swatplus_studio.project_state import (
    default_project_name,
    editor_project_root,
    open_project_state,
    project_logs_dir,
    project_outputs_cache_dir,
    project_retrieval_cache_dir,
    project_setup_check_file,
    project_state_dir,
    read_project_name,
    resolve_txtinout_dir,
    write_project_name,
)


def _editor_project(base: Path, *scenarios: str) -> Path:
    """Create ``base/MyBasin`` shaped like a SWAT+ Editor project."""
    root = base / "MyBasin"
    (root / "Watershed").mkdir(parents=True)
    (root / "MyBasin.sqlite").write_bytes(b"")
    for name in scenarios or ("Default",):
        (root / "Scenarios" / name / "TxtInOut").mkdir(parents=True)
        (root / "Scenarios" / name / "Results").mkdir()
    return root


def test_bare_txtinout_keeps_state_inside_itself(tmp_path: Path) -> None:
    txtinout = tmp_path / "dump" / "TxtInOut"
    txtinout.mkdir(parents=True)
    assert editor_project_root(txtinout) is None
    assert project_state_dir(txtinout) == txtinout / "swatplus_studio_v1"
    app = txtinout / "swatplus_studio_v1" / "app"
    assert project_logs_dir(txtinout) == app / "logs"
    assert project_retrieval_cache_dir(txtinout) == app / "cache" / "retrieval"
    assert project_outputs_cache_dir(txtinout) == app / "cache" / "outputs"


def test_each_scenario_keeps_its_state_in_its_txtinout(tmp_path: Path) -> None:
    root = _editor_project(tmp_path, "Default", "calib")
    default = root / "Scenarios" / "Default" / "TxtInOut" / "swatplus_studio_v1"
    assert editor_project_root(root) == root
    assert project_state_dir(root) == default  # the root opens its Default scenario
    for scenario in ("Default", "calib"):
        txtinout = root / "Scenarios" / scenario / "TxtInOut"
        assert project_state_dir(txtinout) == txtinout / "swatplus_studio_v1"
        assert project_outputs_cache_dir(txtinout) == (
            txtinout / "swatplus_studio_v1" / "app" / "cache" / "outputs"
        )
    assert project_logs_dir(root) == default / "app" / "logs"
    assert project_retrieval_cache_dir(root) == default / "app" / "cache" / "retrieval"
    assert project_setup_check_file(root) == default / "app" / "results" / "setup_check.json"


def test_an_ambiguous_editor_root_keeps_its_state_in_itself(tmp_path: Path) -> None:
    root = _editor_project(tmp_path, "calib", "valid")
    assert project_state_dir(root) == root / "swatplus_studio_v1"


def test_relative_paths_are_resolved_against_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _editor_project(tmp_path)
    txtinout = root / "Scenarios" / "Default" / "TxtInOut"
    monkeypatch.chdir(txtinout)
    assert project_state_dir(Path(".")) == txtinout / "swatplus_studio_v1"


def test_helpers_never_create_directories(tmp_path: Path) -> None:
    root = _editor_project(tmp_path)
    project_logs_dir(root)
    project_retrieval_cache_dir(root)
    project_outputs_cache_dir(root)
    assert not list(root.rglob("swatplus_studio_v1"))


def test_opening_creates_the_folder_and_project_json(tmp_path: Path) -> None:
    txtinout = tmp_path / "URU"
    txtinout.mkdir()
    state = open_project_state(txtinout, version="9.9")
    assert state == txtinout / "swatplus_studio_v1"
    first = json.loads((state / "project.json").read_text(encoding="utf-8"))
    assert first["name"] == "URU"
    assert first["txtinout"] == str(txtinout)
    assert first["swatplus_studio_version"] == "9.9"
    assert first["first_opened"] == first["last_opened"]
    # A later opening keeps the first one and what other parts wrote.
    (state / "project.json").write_text(
        json.dumps(first | {"first_opened": "2026-01-01T00:00:00", "observed": "C:/obs"}),
        encoding="utf-8",
    )
    again = json.loads((open_project_state(txtinout, version="9.9") / "project.json").read_text())
    assert again["first_opened"] == "2026-01-01T00:00:00"
    assert again["observed"] == "C:/obs"


def test_a_txtinout_folder_is_named_after_the_folder_above_it(tmp_path: Path) -> None:
    plain = tmp_path / "Mobile18" / "TxtInOut"
    plain.mkdir(parents=True)
    assert default_project_name(plain) == "Mobile18"
    editor = _editor_project(tmp_path)  # MyBasin/Scenarios/Default/TxtInOut
    assert default_project_name(editor) == "MyBasin"
    assert default_project_name(editor / "Scenarios" / "Default" / "TxtInOut") == "MyBasin"
    named = tmp_path / "URU"
    named.mkdir()
    assert default_project_name(named) == "URU"


def test_the_name_the_user_gives_stays_across_openings(tmp_path: Path) -> None:
    txtinout = tmp_path / "Mobile18" / "TxtInOut"
    txtinout.mkdir(parents=True)
    state = open_project_state(txtinout, version="9.9")
    first = json.loads((state / "project.json").read_text(encoding="utf-8"))
    assert (first["name"], first["named"]) == ("Mobile18", False)
    assert read_project_name(txtinout) == ("Mobile18", False)
    assert write_project_name(txtinout, "  Mobile   Bay, 2018  ") == "Mobile Bay, 2018"
    open_project_state(txtinout, version="9.9")  # a later opening keeps it
    assert read_project_name(txtinout) == ("Mobile Bay, 2018", True)
    again = json.loads((state / "project.json").read_text(encoding="utf-8"))
    assert again["first_opened"] == first["first_opened"] and again["named"] is True
    with pytest.raises(ValueError, match="give the project a name"):
        write_project_name(txtinout, "   ")
    with pytest.raises(ValueError, match="at most 80"):
        write_project_name(txtinout, "x" * 81)


def test_opening_moves_an_older_state_folder_in(tmp_path: Path) -> None:
    txtinout = tmp_path / "TxtInOut"
    (txtinout / ".swatplus-ai" / "logs").mkdir(parents=True)
    (txtinout / ".swatplus-ai" / "logs" / "session-1.jsonl").write_text("{}\n", encoding="utf-8")
    state = open_project_state(txtinout, version="9.9")
    assert (state / "app" / "logs" / "session-1.jsonl").is_file()
    assert not (txtinout / ".swatplus-ai").exists()


def test_resolve_txtinout_dir(tmp_path: Path) -> None:
    txtinout = tmp_path / "TxtInOut"
    txtinout.mkdir()
    assert resolve_txtinout_dir(txtinout) == txtinout

    root = _editor_project(tmp_path / "a", "Default", "calib")
    assert resolve_txtinout_dir(root) == root / "Scenarios" / "Default" / "TxtInOut"
    scenario = root / "Scenarios" / "calib" / "TxtInOut"
    assert resolve_txtinout_dir(scenario) == scenario

    single = _editor_project(tmp_path / "b", "calib")
    assert resolve_txtinout_dir(single) == single / "Scenarios" / "calib" / "TxtInOut"


def test_resolve_txtinout_dir_rejects_ambiguous_editor_root(tmp_path: Path) -> None:
    root = _editor_project(tmp_path, "calib", "valid")
    with pytest.raises(ValueError, match=r"calib, valid"):
        resolve_txtinout_dir(root)


def _old_layout(txtinout: Path) -> Path:
    """A ``swatplus_studio_v1/`` folder as versions up to 1.0.0 wrote it."""
    state = txtinout / "swatplus_studio_v1"
    for name in (
        "project.json",
        "setup_check.json",
        "setup_check_findings.json",
        "calibration_setup.json",
        "calibration_options.json",
        "sensitivity_setup.json",
        "run.json",
        "sensitivity_observed_flow.csv",
    ):
        (state / name).parent.mkdir(parents=True, exist_ok=True)
        (state / name).write_text("{}" if name.endswith(".json") else "channel,date,flow\n")
    for name in ("chats/chat-1.jsonl", "logs/session-1.jsonl", "topology/channels.csv"):
        (state / name).parent.mkdir(parents=True, exist_ok=True)
        (state / name).write_text("x\n")
    for name in ("cache/retrieval/llms-full.txt", "cache/outputs/TxtInOut/channel_day.parquet"):
        (state / name).parent.mkdir(parents=True, exist_ok=True)
        (state / name).write_bytes(b"x")
    observed = state / "observed"
    observed.mkdir()
    for name in (
        "obs_index.csv",
        "stations.json",
        "stations_daily.csv",
        "cha004_obs_daily_ANA-1.csv",
        "cha004_obs_mon_ANA-1.csv",
        "et_lsu.csv",
        "et_lsu.json",
        "last_search.json",
    ):
        (observed / name).write_text("x\n")
    (observed / "my_download").mkdir()  # a Weather Extractor download the user put there
    (state / "run" / "original").mkdir(parents=True)
    (state / "run" / "original" / "time.sim").write_text("x\n")
    (state / "run" / "swatplus_stdout.txt").write_text("x\n")
    app = state / "runs" / "app_v2"
    (app / "workers" / "w1").mkdir(parents=True)
    (app / "iteration1" / "morris").mkdir(parents=True)
    (app / "iteration1" / "morris" / "runs.sqlite").write_bytes(b"x")
    (app / "observed_flow.csv").write_text("x\n")
    (app / "calibration.json").write_text(
        json.dumps({"name": "app", "observed": {"flow": str(app / "observed_flow.csv")}})
    )
    sens = state / "runs" / "sensitivity_v1"
    sens.mkdir(parents=True)
    old_flow = state / "sensitivity_observed_flow.csv"
    (sens / "sensitivity.json").write_text(
        json.dumps({"analysis": {"observed_flow": str(old_flow)}, "observed": "abc"})
    )
    cli = state / "runs" / "uru_cal_v1"
    cli.mkdir(parents=True)
    (cli / "calibration.json").write_text("{}")
    (state / "runs" / "sensitivity_workers" / "w1").mkdir(parents=True)
    return state


def test_opening_moves_an_older_layout_into_this_one(tmp_path: Path) -> None:
    txtinout = tmp_path / "TxtInOut"
    txtinout.mkdir()
    state = _old_layout(txtinout)
    open_project_state(txtinout, version="1.1.0")

    app = state / "app"
    assert (state / "project.json").is_file(), "the record stays on top"
    for name in ("chats/chat-1.jsonl", "logs/session-1.jsonl"):
        assert (app / name).is_file(), name
    assert (app / "topology" / "channels.csv").is_file()
    assert (app / "results" / "setup_check.json").is_file()
    assert (app / "results" / "setup_check_findings.json").is_file()
    for name in ("calibration_setup.json", "calibration_options.json", "sensitivity_setup.json"):
        assert (app / "settings" / name).is_file(), name
    assert (app / "settings" / "last_search.json").is_file()
    assert (app / "cache" / "retrieval" / "llms-full.txt").is_file()
    assert (app / "cache" / "outputs" / "TxtInOut" / "channel_day.parquet").is_file()
    assert (app / "cache" / "sensitivity_observed_flow.csv").is_file()
    assert not (state / "run.json").exists(), "the old executable choice is not kept"

    streamflow = state / "observed" / "streamflow"
    for name in (
        "obs_index.csv",
        "stations.json",
        "stations_daily.csv",
        "cha004_obs_daily_ANA-1.csv",
    ):
        assert (streamflow / name).is_file(), name
    assert (state / "observed" / "et" / "et_lsu.csv").is_file()
    assert (state / "observed" / "my_download").is_dir(), "the user's own files stay"

    runs = state / "runs"
    assert (runs / "simulation" / "original" / "time.sim").is_file()
    assert (runs / "simulation" / "swatplus_stdout.txt").is_file()
    calibration = runs / "calibration" / "v2"
    assert (calibration / "iteration1" / "morris" / "runs.sqlite").is_file()
    stored = json.loads((calibration / "calibration.json").read_text())
    assert stored["observed"]["flow"] == str(calibration / "observed_flow.csv")
    assert (runs / "calibration" / "uru_cal_v1" / "calibration.json").is_file()
    sensitivity = json.loads((runs / "sensitivity" / "v1" / "sensitivity.json").read_text())
    assert sensitivity["analysis"]["observed_flow"] == str(
        app / "cache" / "sensitivity_observed_flow.csv"
    )
    assert (app / "cache" / "workers" / "calibration-v2" / "w1").is_dir()
    assert (app / "cache" / "workers" / "sensitivity" / "w1").is_dir()
    for old in ("chats", "logs", "cache", "topology", "run", "runs/app_v2", "runs/sensitivity_v1"):
        assert not (state / old).exists(), old


def test_moving_the_older_layout_twice_changes_nothing(tmp_path: Path) -> None:
    txtinout = tmp_path / "TxtInOut"
    txtinout.mkdir()
    state = _old_layout(txtinout)
    open_project_state(txtinout, version="1.1.0")
    before = sorted(str(p.relative_to(state)) for p in state.rglob("*"))
    open_project_state(txtinout, version="1.1.0")
    after = sorted(str(p.relative_to(state)) for p in state.rglob("*"))
    assert before == after


def test_the_record_of_1_1_0_moves_up_from_app(tmp_path: Path) -> None:
    txtinout = tmp_path / "TxtInOut"
    (txtinout / "swatplus_studio_v1" / "app").mkdir(parents=True)
    kept = {"name": "Basin", "named": True, "runs": [{"status": "done"}]}
    (txtinout / "swatplus_studio_v1" / "app" / "project.json").write_text(json.dumps(kept))
    state = open_project_state(txtinout, version="1.2.0")
    assert not (state / "app" / "project.json").exists()
    record = json.loads((state / "project.json").read_text(encoding="utf-8"))
    assert (record["name"], record["runs"]) == ("Basin", [{"status": "done"}])
    assert record["swatplus_studio_version"] == "1.2.0"


def test_the_folders_of_1_2_take_the_new_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """swatplusai and swatplusai2 (up to 1.2) become swatplus_studio_v1 and _v2, contents kept."""
    import swatplus_studio.project_state as state

    txtinout = tmp_path / "TxtInOut"
    for name in ("swatplusai", "swatplusai2"):
        (txtinout / name).mkdir(parents=True)
        (txtinout / name / "project.json").write_text(json.dumps({"name": name}), encoding="utf-8")
    monkeypatch.setattr(state, "_OPEN_SUBPROJECTS", {})
    found = state.subprojects(txtinout)
    assert [f.name for f in found] == ["swatplus_studio_v1", "swatplus_studio_v2"]
    assert not (txtinout / "swatplusai").exists() and not (txtinout / "swatplusai2").exists()
    kept = json.loads(
        (txtinout / "swatplus_studio_v2" / "project.json").read_text(encoding="utf-8")
    )
    assert kept == {"name": "swatplusai2"}
    assert [state.subproject_number(f) for f in found] == [1, 2]


def test_a_folder_of_1_2_that_cannot_be_renamed_is_used_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import swatplus_studio.project_state as state

    txtinout = tmp_path / "TxtInOut"
    (txtinout / "swatplusai").mkdir(parents=True)

    def refuse(self: Path, target: Path) -> Path:
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "rename", refuse)
    monkeypatch.setattr(state, "_OPEN_SUBPROJECTS", {})
    assert state.project_state_dir(txtinout) == txtinout.absolute() / "swatplusai"
