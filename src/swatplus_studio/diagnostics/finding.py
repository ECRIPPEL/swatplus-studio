"""Structured findings emitted by the diagnostic rule engine.

A ``Finding`` is the deterministic output of one rule executing against a
parsed :class:`~swatplus_studio.parser.txtinout.TxtInOutProject`. The LLM-facing
layers (prompt assembler, Module 1 report renderer) consume these — they
are the contract between the rule engine and everything downstream. The
message field is already rendered (template substituted from evidence) so
consumers don't re-run the template and risk drifting from the original
rule text.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict

Severity = Literal["info", "warning", "error"]

REFERENCE_HANDLE_PATTERN: Final = r"[A-Za-z0-9_.\-:]+"
"""Character class of a citation handle (the ``<id>`` in ``[doc:<id>]``).

Shared by :class:`~swatplus_studio.diagnostics.rule.Rule`, which validates
``references`` against it, and :mod:`swatplus_studio.prompts.formatter`,
which extracts citations with it, so a rule can never ship a
reference the formatter could not match. Letters, digits and
underscores, plus hyphens, dots and colons
(``io:parameters.bsn:surq-lag``). No ``/``: URLs are not handles and
belong in ``Rule.sources``.
"""


class Finding(BaseModel):
    """One diagnostic observation about a SWAT+ project."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Unique per finding within a run (``<rule id>#<n>``, see
    # :mod:`swatplus_studio.diagnostics.engine`); ``rule_ref`` is the rule id
    # shared by every finding of that rule. Group and filter on
    # ``rule_ref``, key UI lists on ``id``.
    id: str
    severity: Severity
    location: str | None
    evidence: dict[str, Any]
    rule_ref: str
    message: str
    references: tuple[str, ...] = ()
    # Upstream URLs (changelogs, Fortran source) copied from the rule;
    # shown as plain links, never validated as citations.
    sources: tuple[str, ...] = ()


__all__ = ["REFERENCE_HANDLE_PATTERN", "Finding", "Severity"]
