"""Tests for the ``swatplus-studio logs`` sub-app.

The pure helpers live in ``test_logs.py``; this file asserts the
typer surface — exit codes, stdout contents, and the overwrite guard
on ``logs export`` — using the typer :class:`CliRunner`.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from swatplus_studio.telemetry.events import Event
from swatplus_studio.telemetry.logs_cli import _summarize_event, app


def _mk_event(minute: int, event_type: str = "user_action", **fields: object) -> Event:
    return Event(
        event_type=event_type,  # type: ignore[arg-type]
        session_id="sess",
        timestamp=datetime(2026, 4, 18, 12, minute, 0, tzinfo=UTC),
        swatplus_studio_version="0.0.1",
        fields={"i": minute, **fields},
    )


def _write_session(path: Path, events: list[Event]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(event.model_dump_json() + "\n")


@pytest.fixture
def project_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run each test inside a throwaway cwd so ``default_logs_dir()`` points there."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run(args: list[str]) -> object:
    return CliRunner().invoke(app, args)


def test_list_empty_directory_prints_hint(project_cwd: Path) -> None:
    # No logs dir at all: command must succeed and tell the user where
    # to look instead of erroring out.
    result = _run(["list"])
    assert result.exit_code == 0
    assert "No session logs" in result.stdout


def test_list_renders_multiple_sessions_newest_first(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    a = logs_dir / "session-aaaaaaaa1111.jsonl"
    b = logs_dir / "session-bbbbbbbb2222.jsonl"
    _write_session(a, [_mk_event(1)])
    _write_session(b, [_mk_event(2), _mk_event(3)])
    os.utime(a, (1_700_000_000, 1_700_000_000))
    os.utime(b, (1_700_000_100, 1_700_000_100))

    result = _run(["list"])
    assert result.exit_code == 0
    # Both 8-char prefixes must appear; the newer one must come first.
    assert "aaaaaaaa" in result.stdout
    assert "bbbbbbbb" in result.stdout
    assert result.stdout.index("bbbbbbbb") < result.stdout.index("aaaaaaaa")


def test_show_default_picks_newest(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    older = logs_dir / "session-oooooooo1111.jsonl"
    newer = logs_dir / "session-nnnnnnnn2222.jsonl"
    _write_session(older, [_mk_event(1, event_type="file_parsed", filename="old.sim")])
    _write_session(
        newer,
        [_mk_event(5, event_type="file_parsed", filename="new.sim", rows=3, duration_ms=7)],
    )
    os.utime(older, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_000_100, 1_700_000_100))

    result = _run(["show"])
    assert result.exit_code == 0
    assert "new.sim" in result.stdout
    # The older session's filename should not appear when we pick newest.
    assert "old.sim" not in result.stdout


def test_show_last_trims_tail(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    path = logs_dir / "session-aaaaaaaa1111.jsonl"
    _write_session(
        path,
        [
            _mk_event(1, event_type="file_parsed", filename="first.sim"),
            _mk_event(2, event_type="file_parsed", filename="middle.sim"),
            _mk_event(3, event_type="file_parsed", filename="last.sim"),
        ],
    )
    result = _run(["show", "--last", "1"])
    assert result.exit_code == 0
    assert "last.sim" in result.stdout
    # The earlier events must be absent when --last=1 trims them off.
    assert "first.sim" not in result.stdout
    assert "middle.sim" not in result.stdout


def test_show_session_prefix_selects_specific(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    a = logs_dir / "session-aaaaaaaa1111.jsonl"
    b = logs_dir / "session-bbbbbbbb2222.jsonl"
    _write_session(a, [_mk_event(1, event_type="file_parsed", filename="alpha.sim")])
    _write_session(b, [_mk_event(2, event_type="file_parsed", filename="beta.sim")])
    # Make `b` newest so the explicit prefix must override default ordering.
    os.utime(a, (1_700_000_000, 1_700_000_000))
    os.utime(b, (1_700_000_100, 1_700_000_100))

    result = _run(["show", "--session", "aaaaaaaa"])
    assert result.exit_code == 0
    assert "alpha.sim" in result.stdout
    assert "beta.sim" not in result.stdout


def test_show_errors_on_ambiguous_session(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    _write_session(logs_dir / "session-abcd1111.jsonl", [_mk_event(1)])
    _write_session(logs_dir / "session-abcd2222.jsonl", [_mk_event(2)])
    result = _run(["show", "--session", "abcd"])
    assert result.exit_code == 1
    assert "ambiguous" in result.stdout


def test_show_errors_on_missing_logs_dir(project_cwd: Path) -> None:
    result = _run(["show"])
    assert result.exit_code == 1
    assert "Session-log directory not found" in result.stdout or "No session logs" in result.stdout


def test_export_copies_bytes_and_reports_count(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    src = logs_dir / "session-aaaaaaaa1111.jsonl"
    events = [_mk_event(1), _mk_event(2)]
    _write_session(src, events)
    output = project_cwd / "exported.jsonl"

    result = _run(["export", "--output", str(output)])
    assert result.exit_code == 0
    assert output.exists()
    # Byte-for-byte copy is the contract; re-reading the output must yield
    # the exact same line bytes as the source.
    assert output.read_bytes() == src.read_bytes()
    assert "exported 2 events" in result.stdout


def test_export_refuses_to_overwrite(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    _write_session(logs_dir / "session-aaaaaaaa1111.jsonl", [_mk_event(1)])
    output = project_cwd / "existing.jsonl"
    output.write_text("pre-existing content", encoding="utf-8")

    result = _run(["export", "--output", str(output)])
    assert result.exit_code == 1
    assert "Refusing to overwrite" in result.stdout
    # Existing file must be left untouched.
    assert output.read_text(encoding="utf-8") == "pre-existing content"


def test_export_with_session_prefix(project_cwd: Path) -> None:
    logs_dir = project_cwd / "swatplus_studio_v1" / "app" / "logs"
    a = logs_dir / "session-aaaaaaaa1111.jsonl"
    b = logs_dir / "session-bbbbbbbb2222.jsonl"
    _write_session(a, [_mk_event(1)])
    _write_session(b, [_mk_event(2), _mk_event(3)])
    os.utime(a, (1_700_000_000, 1_700_000_000))
    os.utime(b, (1_700_000_100, 1_700_000_100))
    output = project_cwd / "out.jsonl"

    result = _run(["export", "--session", "aaaaaaaa", "--output", str(output)])
    assert result.exit_code == 0
    assert output.read_bytes() == a.read_bytes()


def test_no_args_shows_help(project_cwd: Path) -> None:
    result = _run([])
    assert result.exit_code in (0, 2)
    assert "list" in result.stdout
    assert "show" in result.stdout
    assert "export" in result.stdout


def _editor_logs_dir(base: Path) -> tuple[Path, Path]:
    """Create an Editor-shaped project; return ``(TxtInOut, <TxtInOut>/swatplus_studio_v1/app/logs)``."""
    root = base / "MyBasin"
    txtinout = root / "Scenarios" / "Default" / "TxtInOut"
    txtinout.mkdir(parents=True)
    return txtinout, txtinout / "swatplus_studio_v1" / "app" / "logs"


def test_project_option_reads_logs_of_another_project(project_cwd: Path) -> None:
    txtinout, logs_dir = _editor_logs_dir(project_cwd / "projects")
    session = logs_dir / "session-pppppppp1111.jsonl"
    _write_session(session, [_mk_event(1, event_type="file_parsed", filename="proj.sim")])
    root = txtinout.parent.parent.parent

    # The cwd has no logs; --project points at the project, by its root
    # or by its TxtInOut, and both resolve to the Default scenario's logs.
    assert "No session logs" in _run(["list"]).stdout
    for target in (root, txtinout):
        listed = _run(["list", "--project", str(target)])
        assert listed.exit_code == 0, listed.stdout
        assert "pppppppp" in listed.stdout

    shown = _run(["show", "--project", str(txtinout)])
    assert shown.exit_code == 0
    assert "proj.sim" in shown.stdout

    output = project_cwd / "exported.jsonl"
    exported = _run(["export", "--project", str(root), "--output", str(output)])
    assert exported.exit_code == 0
    assert output.read_bytes() == session.read_bytes()


def test_default_project_is_resolved_from_cwd(
    project_cwd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Running from inside an Editor scenario's TxtInOut finds the logs
    # that ``check`` wrote in its swatplus_studio_v1 folder.
    txtinout, logs_dir = _editor_logs_dir(project_cwd / "projects")
    _write_session(logs_dir / "session-cccccccc1111.jsonl", [_mk_event(1)])
    monkeypatch.chdir(txtinout)
    result = _run(["list"])
    assert result.exit_code == 0
    assert "cccccccc" in result.stdout


def _llm_call_event(**overrides: object) -> Event:
    # Field names exactly as ``swatplus_studio.llm.backends`` emit them.
    fields: dict[str, object] = {
        "provider": "anthropic",
        "model": "claude-haiku-4-5-20251001",
        "input_tokens": 812,
        "output_tokens": 164,
        "finish_reason": "stop",
        "duration_ms": 2345,
        "streaming": True,
    }
    fields.update(overrides)
    return Event(
        event_type="llm_call",
        session_id="sess",
        timestamp=datetime(2026, 4, 18, 12, 0, 0, tzinfo=UTC),
        swatplus_studio_version="0.0.1",
        fields=fields,
    )


def test_llm_call_summary_reads_the_emitted_fields() -> None:
    # The summary used to look for ``latency_ms``, which no backend emits,
    # so the duration never showed.
    summary = _summarize_event(_llm_call_event())
    assert summary == (
        "provider='anthropic' model='claude-haiku-4-5-20251001' tokens=812/164 "
        "duration_ms=2345 finish_reason='stop' streaming"
    )


def test_llm_call_summary_shows_the_exception_of_a_failed_call() -> None:
    summary = _summarize_event(
        _llm_call_event(
            finish_reason="error",
            input_tokens=0,
            output_tokens=0,
            streaming=False,
            exception="LLMError",
        )
    )
    assert "finish_reason='error'" in summary
    assert "exception=LLMError" in summary
    assert "streaming" not in summary


def test_show_renders_llm_call_fields(project_cwd: Path) -> None:
    path = project_cwd / "swatplus_studio_v1" / "app" / "logs" / "session-aaaaaaaa1111.jsonl"
    _write_session(path, [_llm_call_event()])
    result = CliRunner().invoke(app, ["show"], env={"COLUMNS": "250"})
    assert result.exit_code == 0, result.output
    assert "provider='anthropic'" in result.stdout
    assert "tokens=812/164" in result.stdout
    assert "duration_ms=2345" in result.stdout
    assert "finish_reason='stop'" in result.stdout


def _rule_event(**fields: object) -> Event:
    return Event(
        event_type="rule_evaluated",
        session_id="sess",
        timestamp=datetime(2026, 4, 18, 12, 0, 0, tzinfo=UTC),
        swatplus_studio_version="0.0.1",
        fields=fields,
    )


def test_rule_evaluated_summary_shows_an_isolated_rule_error() -> None:
    summary = _summarize_event(
        _rule_event(
            rule_id="setup.warmup_length",
            stage="setup",
            finding_count=1,
            duration_ms=3,
            error="ZeroDivisionError",
        )
    )
    assert summary == (
        "rule_id='setup.warmup_length' finding_count=1 duration_ms=3 error=ZeroDivisionError"
    )


def test_rule_evaluated_summary_without_error_is_unchanged() -> None:
    summary = _summarize_event(
        _rule_event(rule_id="setup.warmup_length", stage="setup", finding_count=0, duration_ms=2)
    )
    assert summary == "rule_id='setup.warmup_length' finding_count=0 duration_ms=2"
    assert "error" not in summary


def test_show_renders_rule_error(project_cwd: Path) -> None:
    path = project_cwd / "swatplus_studio_v1" / "app" / "logs" / "session-aaaaaaaa1111.jsonl"
    _write_session(
        path,
        [_rule_event(rule_id="hru.fk", finding_count=1, duration_ms=4, error="KeyError")],
    )
    result = CliRunner().invoke(app, ["show"], env={"COLUMNS": "250"})
    assert result.exit_code == 0, result.output
    assert "error=KeyError" in result.stdout
