"""Deterministic rule engine for SWAT+ project diagnostics.

Public surface:

* :class:`DiagnosticEngine` — loads YAML rules and runs them against a
  parsed :class:`~swatplus_studio.parser.txtinout.TxtInOutProject`.
* :class:`Finding` — one structured observation emitted by the engine.
* :class:`Rule` — declarative metadata backing a single diagnostic check.
* :class:`CheckResult` — raw output of a check function before the engine
  wraps it into a :class:`Finding`.
* :func:`register_check` — decorator that binds a Python function to the
  name a YAML rule references via its ``check:`` field.
* :data:`INTERNAL_ERROR_KEY` - evidence key marking a finding that
  reports a rule the tool failed to evaluate, not a project problem.
"""

from __future__ import annotations

# Side-effect import: loading the ``checks`` subpackage runs every
# ``@register_check(...)`` decorator that backs a bundled YAML rule, so
# ``DiagnosticEngine.from_builtin_rules()`` finds its check functions
# without callers having to remember to import them.
from swatplus_studio.diagnostics import checks as _checks  # noqa: F401
from swatplus_studio.diagnostics.drift import (
    DriftCategory,
    DriftRecord,
    DriftRegistry,
    current_registry,
    record_drift,
)
from swatplus_studio.diagnostics.engine import INTERNAL_ERROR_KEY, DiagnosticEngine
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.diagnostics.registry import CheckResult, register_check
from swatplus_studio.diagnostics.rule import Rule

__all__ = [
    "INTERNAL_ERROR_KEY",
    "CheckResult",
    "DiagnosticEngine",
    "DriftCategory",
    "DriftRecord",
    "DriftRegistry",
    "Finding",
    "Rule",
    "current_registry",
    "record_drift",
    "register_check",
]
