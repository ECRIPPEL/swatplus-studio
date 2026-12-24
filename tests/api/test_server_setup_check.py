"""Tests for the setup check job (``POST`` / ``GET /api/setup-check``) and its progress."""

from __future__ import annotations

import shutil
import time
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi.testclient import TestClient
from swatplus_ai.prompts.builder import EVIDENCE_CHARS

import swatplus_studio.api.server as server
from swatplus_studio.assistant.summary import summarize_project
from swatplus_studio.diagnostics import DiagnosticEngine
from swatplus_studio.parser.txtinout import TxtInOutProject

FIXTURE = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"


def _copy(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "TxtInOut"))


def _wait(client: TestClient) -> dict[str, object]:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        status = client.get("/api/setup-check").json()
        if status["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("the setup check did not finish")


def test_read_and_rules_report_their_steps() -> None:
    steps: list[tuple[int, int, str]] = []
    project = TxtInOutProject.read(FIXTURE, progress=lambda d, t, i: steps.append((d, t, i)))
    total = steps[0][1]
    assert steps[0] == (0, total, "file.cio")
    assert steps[-1] == (total - 1, total, "output files")
    assert "hru-data.hru" in {item for _, _, item in steps}
    rules: list[tuple[int, int, str]] = []
    DiagnosticEngine.from_builtin_rules().run(
        project, stage="setup", progress=lambda d, t, i: rules.append((d, t, i))
    )
    assert rules and rules[0][0] == 0 and rules[-1][0] == rules[-1][1] - 1
    assert all(rule_id.startswith(("setup.", "wx.", "hru.", "chan.")) for _, _, rule_id in rules)


def test_the_check_runs_only_when_asked(tmp_path: Path) -> None:
    client = TestClient(server.create_app(_copy(tmp_path)))
    assert client.get("/api/setup-check").json()["state"] == "idle"
    started = client.post("/api/setup-check", json={})
    assert started.status_code == 202
    status = _wait(client)
    assert status["state"] == "done"
    assert isinstance(status["findings"], list)
    assert status["checkedAt"]
    # The result stays until the next run.
    assert client.get("/api/setup-check").json()["state"] == "done"


def test_the_check_reads_the_files_again(tmp_path: Path) -> None:
    project = _copy(tmp_path)
    client = TestClient(server.create_app(project))
    client.post("/api/setup-check", json={})
    before = {f["ruleId"] for f in _wait(client)["findings"]}  # type: ignore[union-attr]
    assert "setup.files_present" not in before
    (project / "object.cnt").unlink()  # edited outside SWAT+ Studio after the project opened
    client.post("/api/setup-check", json={})
    after = {f["ruleId"] for f in _wait(client)["findings"]}  # type: ignore[union-attr]
    assert "setup.files_present" in after
    # Every screen now serves the project as read by the check.
    assert client.get("/api/project").json()["subbasins"] >= 0


def test_a_check_that_cannot_read_the_project_fails(tmp_path: Path) -> None:
    project = _copy(tmp_path)
    client = TestClient(server.create_app(project))
    (project / "file.cio").write_text("not a file.cio\n", encoding="utf-8")
    client.post("/api/setup-check", json={})
    status = _wait(client)
    assert status["state"] == "failed"
    assert "cannot load the SWAT+ project" in str(status["error"])


def test_no_project_and_no_json_body(tmp_path: Path) -> None:
    client = TestClient(server.create_app(None))
    assert client.get("/api/setup-check").status_code == 409
    assert client.post("/api/setup-check", json={}).status_code == 409
    client = TestClient(server.create_app(_copy(tmp_path)))
    assert client.post("/api/setup-check", content="").status_code == 415


def test_a_second_run_while_one_runs_is_refused(tmp_path: Path) -> None:
    client = TestClient(server.create_app(_copy(tmp_path)))
    check = server._SetupCheck()
    assert check.start() is True
    assert check.start() is False
    check.fail("stopped")
    assert check.start() is True
    del client


def test_the_last_check_is_kept_in_the_project(tmp_path: Path) -> None:
    project = _copy(tmp_path)
    client = TestClient(server.create_app(project))
    client.post("/api/setup-check", json={})
    done = _wait(client)
    # A later session (the app opened again) starts from the saved check.
    again = TestClient(server.create_app(project)).get("/api/setup-check").json()
    assert again["state"] == "done"
    assert again["checkedAt"] == done["checkedAt"]
    assert again["findings"] == done["findings"]


def test_the_saved_check_lives_in_the_txtinout(tmp_path: Path) -> None:
    from swatplus_studio.project_state import project_setup_check_file

    root = tmp_path / "Basin"
    txtinout = root / "Scenarios" / "Default" / "TxtInOut"
    txtinout.mkdir(parents=True)
    assert (
        project_setup_check_file(txtinout)
        == txtinout / "swatplus_studio_v1" / "app" / "results" / "setup_check.json"
    )
    assert (
        project_setup_check_file(root)
        == txtinout / "swatplus_studio_v1" / "app" / "results" / "setup_check.json"
    )
    bare = tmp_path / "TxtInOut"
    bare.mkdir()
    assert (
        project_setup_check_file(bare)
        == bare / "swatplus_studio_v1" / "app" / "results" / "setup_check.json"
    )


def test_the_ai_details_one_finding(tmp_path: Path, no_real_retrieval: None) -> None:
    from swatplus_ai.llm.backends.mock import MockBackend

    project = _copy(tmp_path)
    (project / "object.cnt").unlink()  # a finding to detail: setup.files_present
    client = TestClient(server.create_app(project, backend=MockBackend()))
    client.post("/api/setup-check", json={})
    findings = _wait(client)["findings"]
    assert isinstance(findings, list) and findings
    first = findings[0]
    res = client.post("/api/setup-check/explain", json={"findingId": first["id"]})
    assert res.status_code == 200
    assert res.text.strip()
    unknown = client.post("/api/setup-check/explain", json={"findingId": "nope#1"})
    assert unknown.status_code == 404
    assert client.post("/api/setup-check/explain", content="x").status_code == 415


def test_detailing_needs_an_llm_backend(tmp_path: Path) -> None:
    client = TestClient(server.create_app(_copy(tmp_path)))
    res = client.post("/api/setup-check/explain", json={"findingId": "x#1"})
    assert res.status_code == 501


def test_the_detail_prompt_is_one_fixed_question() -> None:
    from swatplus_ai.prompts import build_finding_detail_prompt

    from swatplus_studio.diagnostics.finding import Finding

    finding = Finding(
        id="setup.files_present#1",
        severity="error",
        location="file.cio",
        evidence={"missing": "object.cnt"},
        rule_ref="setup.files_present",
        message="object.cnt is missing",
    )
    summary = summarize_project(TxtInOutProject.read(FIXTURE))
    system, user = build_finding_detail_prompt(finding, summary)
    assert user.content == "Detail this error of the setup check for my project."
    assert "object.cnt is missing" in system.content
    assert "What to check or change" in system.content
    assert '- evidence: {"missing": "object.cnt"}' in system.content, "the values it reads"
    long = finding.model_copy(update={"evidence": {"hrus": list(range(3000))}})
    shown = build_finding_detail_prompt(long, summary)[0].content
    assert "(cut)" in shown and len(shown) < len(system.content) + EVIDENCE_CHARS + 200


def test_an_answer_citing_a_passage_it_was_not_given_says_so(
    tmp_path: Path, no_real_retrieval: None
) -> None:
    class Citing:
        """A backend whose answer cites a documentation passage it was never given."""

        async def stream(self, messages: object, **_: object) -> AsyncIterator[str]:
            yield "Check the file "
            yield "[doc:io:nowhere]."

    project = _copy(tmp_path)
    (project / "object.cnt").unlink()
    client = TestClient(server.create_app(project, backend=Citing()))  # type: ignore[arg-type]
    client.post("/api/setup-check", json={})
    first = _wait(client)["findings"][0]
    answer = client.post("/api/setup-check/explain", json={"findingId": first["id"]}).text
    assert answer.startswith("Check the file [doc:io:nowhere].")
    assert answer.endswith(
        "_Not among the documentation passages SWAT+ai gave the AI: [doc:io:nowhere]._"
    )
    assert server.unknown_citations_note([]) == ""


def test_opening_a_project_does_not_run_the_setup_rules(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # The rules run when the Setup Check asks: opening only reads the project.
    def refuse(*_: object, **__: object) -> list[object]:
        raise AssertionError("the setup rules ran while the project opened")

    monkeypatch.setattr(DiagnosticEngine, "run", refuse)
    client = TestClient(server.create_app(_copy(tmp_path)))
    assert client.get("/api/findings").json() == []
    assert client.get("/api/project").json()["readyToRun"] is True


def test_the_last_check_is_read_back_when_the_project_opens(tmp_path: Path) -> None:
    from swatplus_studio.project_state import project_setup_findings_file

    txtinout = _copy(tmp_path)
    client = TestClient(server.create_app(txtinout))
    client.post("/api/setup-check", json={})
    checked = _wait(client)
    assert checked["state"] == "done"
    assert project_setup_findings_file(txtinout).is_file()

    reopened = TestClient(server.create_app(txtinout))
    # The screen's result and the findings whole (for the AI's detail) come back.
    assert reopened.get("/api/setup-check").json()["findings"] == checked["findings"]
    ids = [f["id"] for f in reopened.get("/api/findings").json()]
    assert ids == [f["id"] for f in checked["findings"]]  # type: ignore[union-attr]
    has_error = any(f["severity"] == "error" for f in checked["findings"])  # type: ignore[union-attr]
    assert reopened.get("/api/project").json()["readyToRun"] is (not has_error)
