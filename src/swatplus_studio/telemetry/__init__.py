"""Passive, local-only structured logging for SWAT+ Studio.

The telemetry module is the software's eyes on its own behavior. Parsers
and the diagnostic engine call :func:`emit` at boundary points (file
parsed, rule fired, LLM call made, CLI command invoked) and the current
:class:`~swatplus_studio.telemetry.sinks.Sink` persists the resulting
:class:`~swatplus_studio.telemetry.events.Event` — by default into a
``swatplus_studio_v1/app/logs/session-<uuid>.jsonl`` file inside the user's
project.

Four design rules govern this surface, all load-bearing:

1. **Local-only.** No network sink exists, not even a disabled one. That
   door is closed deliberately: any future aggregate sharing would be a
   separate, opt-in feature.
2. **No runtime feedback loop.** Nothing in the rest of the codebase
   reads past log files. The log informs humans between releases, not
   the running process.
3. **Redact at write time.** ``fields`` passes through
   :func:`~swatplus_studio.telemetry.redact.redact` before the
   :class:`Event` is built, so sharing a session log is safe by default.
4. **Non-blocking.** A sink failure must never propagate into parsing /
   diagnostics. :func:`emit` swallows the first exception, warns once on
   stderr, and silently no-ops the rest of the session.

This module holds process-wide state (the default sink, the session id,
the pre-``configure()`` ring buffer, the one-shot failure flag, and the
enable flag cached for the current session). The state lives at module
scope because emission has to be a one-liner at call sites; a
class-based logger would put a wrapper in every instrument site for no
gain.
"""

from __future__ import annotations

import contextlib
import uuid
import warnings
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from swatplus_studio import __version__
from swatplus_studio.telemetry import config as _config
from swatplus_studio.telemetry.config import ENV_DISABLE, is_enabled, set_enabled
from swatplus_studio.telemetry.events import Event, EventType
from swatplus_studio.telemetry.redact import REDACTED_MARKER, redact
from swatplus_studio.telemetry.sinks import InMemorySink, JsonlFileSink, NullSink, Sink

_BUFFER_MAXLEN = 50

_DEFAULT_SINK: Sink | None = None
_SESSION_ID: str | None = None
_BUFFER: deque[Event] = deque(maxlen=_BUFFER_MAXLEN)
_SINK_FAILURE_WARNED: bool = False
# ``(session_id, enabled)``: :func:`emit` reads the on/off flag (an env var
# plus a TOML file) once per session instead of on every event. Keyed by
# session id so a new session (or a reset ``_SESSION_ID``) re-reads it.
_ENABLED_CACHE: tuple[str, bool] | None = None


def new_session_id() -> str:
    """Return a fresh uuid4 hex string suitable for an ``Event.session_id``."""
    return uuid.uuid4().hex


def _session_id() -> str:
    global _SESSION_ID
    if _SESSION_ID is None:
        _SESSION_ID = new_session_id()
    return _SESSION_ID


def start_session(sink_factory: Callable[[str], Sink]) -> str:
    """Mint a fresh session id, build a sink around it, and configure it.

    One-shot helper for CLI boot: the caller needs the session id to
    decide *where* the sink writes (session-scoped filename) while the
    telemetry module needs that same id for every subsequent
    :func:`emit`. Doing the two steps together removes the window where
    a stray ``emit`` could fire against a half-configured module.

    Returns the new session id so the caller can log it, display it, or
    use it to locate the on-disk log.
    """
    global _SESSION_ID
    session_id = new_session_id()
    _SESSION_ID = session_id
    configure(sink_factory(session_id))
    return session_id


def configure(sink: Sink) -> None:
    """Install ``sink`` as the process-wide telemetry destination.

    Events emitted before the first :func:`configure` call are held in a
    bounded in-memory ring buffer (at most :data:`_BUFFER_MAXLEN` events)
    and flushed to the new sink here. That covers the narrow window
    between "CLI boots" and "wiring is complete" without losing early
    ``session_start`` events.
    """
    global _DEFAULT_SINK, _ENABLED_CACHE
    previous = _DEFAULT_SINK
    _DEFAULT_SINK = sink
    # A new destination is a natural point to pick up a changed on/off flag.
    _ENABLED_CACHE = None
    if previous is not None and previous is not sink:
        # Release the old sink's file handle; a failing close must not
        # break the caller any more than a failing write would.
        with contextlib.suppress(Exception):
            previous.close()
    while _BUFFER:
        _write_event(_BUFFER.popleft())


def _write_event(event: Event) -> None:
    """Forward ``event`` to the current sink, swallowing any failure."""
    global _DEFAULT_SINK, _SINK_FAILURE_WARNED
    sink = _DEFAULT_SINK
    if sink is None:
        return
    try:
        sink.write(event)
    except Exception as exc:
        # Intentionally broad: telemetry must never propagate into hot
        # paths regardless of the sink's failure mode (disk full,
        # permission denied, broken stream, serialization bug).
        if not _SINK_FAILURE_WARNED:
            _SINK_FAILURE_WARNED = True
            warnings.warn(
                f"Telemetry sink write failed; switching to no-op for this session: {exc}",
                stacklevel=2,
            )
        _DEFAULT_SINK = NullSink()


def _enabled_for_session() -> bool:
    """Return :func:`config.is_enabled`, evaluated once per session."""
    global _ENABLED_CACHE
    session_id = _session_id()
    if _ENABLED_CACHE is None or _ENABLED_CACHE[0] != session_id:
        _ENABLED_CACHE = (session_id, _config.is_enabled())
    return _ENABLED_CACHE[1]


def _jsonable(value: Any) -> Any:
    """Coerce ``value`` into something every sink can serialize.

    JSON scalars, :class:`~pathlib.Path` (which :func:`redact` shortens to
    its basename) and containers pass through, rebuilt recursively; any
    other object becomes ``str(value)``. Without this, one exotic value
    would make the JSONL sink raise, and :func:`_write_event` would turn
    telemetry off for the rest of the session. The string form still goes
    through :func:`redact`, so a secret inside a ``repr`` is scrubbed.
    """
    if value is None or isinstance(value, str | bool | int | float | Path):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | set | frozenset):
        return [_jsonable(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_jsonable(v) for v in value)
    return str(value)


def emit(event_type: EventType, **fields: Any) -> None:
    """Record one telemetry event, if telemetry is enabled.

    When telemetry is disabled via config or env var, no :class:`Event`
    is constructed, so the call is effectively free. The flag is read
    once per session (see :data:`_ENABLED_CACHE`).
    """
    if not _enabled_for_session():
        return
    redacted_fields = redact(_jsonable(dict(fields)))
    event = Event(
        event_type=event_type,
        session_id=_session_id(),
        timestamp=datetime.now(tz=UTC),
        swatplus_studio_version=__version__,
        fields=redacted_fields,
    )
    if _DEFAULT_SINK is None:
        _BUFFER.append(event)
        return
    _write_event(event)


def _forward_assistant_events() -> None:
    """Record the AI assistant's events (its LLM calls) with the Studio's own."""
    try:
        from swatplus_ai import events
    except ImportError:  # the Studio without its assistant
        return
    events.add_listener(_from_assistant)


def _from_assistant(event_type: str, fields: dict[str, Any]) -> None:
    emit(event_type, **fields)  # type: ignore[arg-type]


_forward_assistant_events()


__all__ = [
    "ENV_DISABLE",
    "REDACTED_MARKER",
    "Event",
    "EventType",
    "InMemorySink",
    "JsonlFileSink",
    "NullSink",
    "Sink",
    "configure",
    "emit",
    "is_enabled",
    "new_session_id",
    "redact",
    "set_enabled",
    "start_session",
]
