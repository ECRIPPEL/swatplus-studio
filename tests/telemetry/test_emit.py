"""Integration tests for :func:`swatplus_studio.telemetry.emit`."""

from __future__ import annotations

import json
import warnings
from datetime import UTC, datetime
from pathlib import Path

import pytest

import swatplus_studio.telemetry as telemetry
from swatplus_studio.telemetry.events import Event
from swatplus_studio.telemetry.sinks import InMemorySink, JsonlFileSink, NullSink


def test_emit_lands_in_configured_sink(enable_telemetry: None) -> None:
    sink = InMemorySink()
    telemetry.configure(sink)
    telemetry.emit("session_start", reason="cli-boot")
    assert len(sink.events) == 1
    event = sink.events[0]
    assert event.event_type == "session_start"
    assert event.fields == {"reason": "cli-boot"}
    assert event.session_id  # auto-generated


def test_emit_redacts_fields_before_writing(enable_telemetry: None) -> None:
    sink = InMemorySink()
    telemetry.configure(sink)
    telemetry.emit(
        "file_parsed",
        path="/home/alice/project/TxtInOut/time.sim",
        user_email="bob@example.com",
    )
    fields = sink.events[0].fields
    assert fields["path"] == "time.sim"
    assert fields["user_email"] == "<REDACTED>"


def test_emit_disabled_does_not_touch_sink(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("swatplus_studio.telemetry.config.is_enabled", lambda: False)
    sink = InMemorySink()
    telemetry.configure(sink)
    telemetry.emit("session_start")
    assert sink.events == []


def test_emit_buffers_before_configure_then_flushes(enable_telemetry: None) -> None:
    telemetry.emit("session_start", ordinal=0)
    telemetry.emit("user_action", ordinal=1)
    sink = InMemorySink()
    telemetry.configure(sink)
    # Both buffered events arrive, in order.
    assert [e.fields["ordinal"] for e in sink.events] == [0, 1]


def test_pre_configure_buffer_drops_oldest_when_full(enable_telemetry: None) -> None:
    limit = telemetry._BUFFER_MAXLEN
    for i in range(limit + 5):
        telemetry.emit("user_action", ordinal=i)
    sink = InMemorySink()
    telemetry.configure(sink)
    assert len(sink.events) == limit
    # The 5 oldest entries were dropped; the buffer kept the most recent.
    ordinals = [e.fields["ordinal"] for e in sink.events]
    assert ordinals[0] == 5
    assert ordinals[-1] == limit + 4


def test_sink_failure_is_non_blocking_and_warns_once(enable_telemetry: None) -> None:
    class BadSink:
        def write(self, event: Event) -> None:
            raise OSError("disk full")

        def close(self) -> None:
            return None

    telemetry.configure(BadSink())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        telemetry.emit("session_start")
        telemetry.emit("user_action")
        telemetry.emit("session_end")

    # Exactly one warning, regardless of how many emits hit the bad sink.
    relevant = [w for w in caught if "Telemetry sink write failed" in str(w.message)]
    assert len(relevant) == 1
    # After the first failure, the default sink switches to NullSink so
    # subsequent emits no-op instead of raising again.
    assert isinstance(telemetry._DEFAULT_SINK, NullSink)


def test_new_session_id_is_unique() -> None:
    ids = {telemetry.new_session_id() for _ in range(10)}
    assert len(ids) == 10


def test_session_id_is_stable_within_a_session(enable_telemetry: None) -> None:
    sink = InMemorySink()
    telemetry.configure(sink)
    telemetry.emit("session_start")
    telemetry.emit("user_action")
    assert sink.events[0].session_id == sink.events[1].session_id


def test_enable_flag_is_read_once_per_session(monkeypatch: pytest.MonkeyPatch) -> None:
    # ``is_enabled`` reads an env var and a TOML file; emit used to do
    # that on every single event.
    calls = {"n": 0}

    def _counting_is_enabled() -> bool:
        calls["n"] += 1
        return True

    monkeypatch.setattr("swatplus_studio.telemetry.config.is_enabled", _counting_is_enabled)
    sink = InMemorySink()
    telemetry.configure(sink)
    for i in range(5):
        telemetry.emit("user_action", ordinal=i)
    assert calls["n"] == 1
    assert len(sink.events) == 5

    # A new session re-reads the flag.
    telemetry.start_session(lambda _session_id: InMemorySink())
    telemetry.emit("session_start")
    assert calls["n"] == 2


def test_disabled_flag_is_cached_for_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def _counting_disabled() -> bool:
        calls["n"] += 1
        return False

    monkeypatch.setattr("swatplus_studio.telemetry.config.is_enabled", _counting_disabled)
    sink = InMemorySink()
    telemetry.configure(sink)
    for _ in range(3):
        telemetry.emit("user_action")
    assert sink.events == []
    assert calls["n"] == 1


def test_configure_closes_the_previous_sink(enable_telemetry: None) -> None:
    class RecordingSink(InMemorySink):
        def __init__(self) -> None:
            super().__init__()
            self.closed = 0

        def close(self) -> None:
            self.closed += 1

    first, second = RecordingSink(), RecordingSink()
    telemetry.configure(first)
    telemetry.configure(second)
    assert first.closed == 1
    assert second.closed == 0
    # Re-installing the same sink must not close it.
    telemetry.configure(second)
    assert second.closed == 0


def test_configure_survives_a_failing_close(enable_telemetry: None) -> None:
    class BadClose(InMemorySink):
        def close(self) -> None:
            raise OSError("handle already gone")

    telemetry.configure(BadClose())
    replacement = InMemorySink()
    telemetry.configure(replacement)
    telemetry.emit("session_start")
    assert len(replacement.events) == 1


def test_unserializable_values_are_stringified_not_fatal(
    tmp_path: Path, enable_telemetry: None
) -> None:
    # One exotic value used to make the JSONL sink raise, which switched
    # telemetry off for the rest of the session.
    class Opaque:
        def __repr__(self) -> str:
            return "Opaque(sk-ant-abc123def456ghi789jkl012mno)"

    log = tmp_path / "session.jsonl"
    sink = JsonlFileSink(log)
    telemetry.configure(sink)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        telemetry.emit(
            "user_action",
            obj=Opaque(),
            when=datetime(2026, 1, 2, tzinfo=UTC),
            tags={"b", "a"},
            nested={1: [Opaque()]},
        )
        telemetry.emit("session_end", exit_code=0)
    sink.close()

    lines = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [line["event_type"] for line in lines] == ["user_action", "session_end"]
    fields = lines[0]["fields"]
    # The string form still went through redaction.
    assert fields["obj"] == "Opaque(<REDACTED>)"
    assert fields["when"].startswith("2026-01-02")
    assert sorted(fields["tags"]) == ["a", "b"]
    assert fields["nested"] == {"1": ["Opaque(<REDACTED>)"]}
    assert not isinstance(telemetry._DEFAULT_SINK, NullSink)
