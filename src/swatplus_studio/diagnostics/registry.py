"""Check-function registry for the diagnostic engine.

Each diagnostic rule's imperative half is a plain Python function that
inspects a parsed :class:`~swatplus_studio.parser.txtinout.TxtInOutProject`
and returns zero, one, or many :class:`CheckResult` objects — the engine
pairs each result with the rule's declarative metadata (severity, id,
message template, references) to produce a :class:`Finding`.

Registering by name (decorator) instead of by import path keeps YAML
rule files terse (``check: setup.files_present`` rather than a dotted
``swatplus_studio.diagnostics.checks.setup:files_present``) and gives the
engine one lookup point where it can fail loudly at construction time
if a rule references a name nobody registered.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from swatplus_studio.diagnostics.finding import Severity

if TYPE_CHECKING:
    from swatplus_studio.parser.txtinout import TxtInOutProject


class CheckResult(BaseModel):
    """One raw observation produced by a check function.

    The engine converts this into a :class:`Finding` by copying the
    rule's id / severity / message / references onto it. ``location``
    is a free-form human-readable pointer (e.g.
    ``"hru-data.hru:row=42"`` or ``"outputs.basin_wb_aa"``); ``evidence``
    supplies the substitution mapping for the rule's ``message`` template
    and is also attached verbatim to the finding for downstream callers.

    ``severity`` is normally left at ``None``, in which case the engine
    falls back to the rule's declared severity. Checks override it on a
    per-result basis only when a single rule emits findings whose
    seriousness depends on the branch that fired (e.g.
    ``setup.sim_period_sanity`` treats an inverted year range as an
    ``error`` but a merely-short span as a ``warning``).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    location: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    severity: Severity | None = None


CheckFn = Callable[
    ["TxtInOutProject"],
    "CheckResult | list[CheckResult] | None",
]

_CHECKS: dict[str, CheckFn] = {}

# The thresholds in force for the check running now: the rule's defaults,
# or the values a project set (see rule_settings). Set by the engine around
# each check; a check called on its own gets its rule's defaults.
_THRESHOLDS: ContextVar[Mapping[str, float] | None] = ContextVar("thresholds", default=None)


def threshold(name: str) -> float:
    """The value in force of the running rule's threshold ``name`` (its ``parameters``).

    Raises :class:`LookupError` when the rule declares no such threshold:
    a check and its YAML must agree.
    """
    values = _THRESHOLDS.get()
    if values is None or name not in values:
        raise LookupError(f"no threshold {name!r} declared for the running rule")
    return values[name]


@contextmanager
def thresholds_in_force(values: Mapping[str, float]) -> Iterator[None]:
    """Run a check with ``values`` as its thresholds."""
    token = _THRESHOLDS.set(dict(values))
    try:
        yield
    finally:
        _THRESHOLDS.reset(token)


@functools.cache
def _builtin_defaults() -> dict[str, dict[str, float]]:
    """Check name to the default thresholds its built-in rule declares."""
    defaults: dict[str, dict[str, float]] = {}
    for path in sorted((Path(__file__).resolve().parent / "rules").glob("*.yaml")):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(raw, dict) and isinstance(raw.get("check"), str):
            parameters = raw.get("parameters") or {}
            defaults[raw["check"]] = {
                key: float(value["value"]) for key, value in parameters.items()
            }
    return defaults


def register_check(name: str) -> Callable[[CheckFn], CheckFn]:
    """Decorator: register a check function under ``name``.

    Raises :class:`ValueError` if ``name`` is already registered, so
    typos and accidental double-registration fail fast at import time.
    Called outside the engine (a test, a script), the check runs with the
    default thresholds of its built-in rule.
    """

    def decorator(fn: CheckFn) -> CheckFn:
        if name in _CHECKS:
            raise ValueError(f"Check already registered: {name!r}")

        @functools.wraps(fn)
        def with_thresholds(project: TxtInOutProject) -> CheckResult | list[CheckResult] | None:
            if _THRESHOLDS.get() is not None:
                return fn(project)
            with thresholds_in_force(_builtin_defaults().get(name, {})):
                return fn(project)

        _CHECKS[name] = with_thresholds
        return with_thresholds

    return decorator


def get_check(name: str) -> CheckFn:
    """Look up a registered check function; raise ``KeyError`` if missing."""
    try:
        return _CHECKS[name]
    except KeyError as exc:
        raise KeyError(f"No check registered under name {name!r}") from exc


__all__ = [
    "CheckFn",
    "CheckResult",
    "get_check",
    "register_check",
    "threshold",
    "thresholds_in_force",
]
