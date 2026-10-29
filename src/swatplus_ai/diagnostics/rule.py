"""YAML-loaded rule metadata for the diagnostic engine.

A :class:`Rule` is the declarative half of a diagnostic check. The
imperative half — the actual computation that inspects the parsed
project — lives as a Python function registered under ``Rule.check`` in
the check registry. Keeping the two apart means contributors can drop a
YAML file to add severity / stage / message metadata for an existing
check, without touching Python; it also means the engine can validate
rule structure (fields, stages, severity levels) up-front via pydantic.

The architecture doc sketches an inline YAML DSL (``check: et / precip
not in [0.55, 0.90]``). That is deliberately replaced by a
function-name-in-registry lookup here, because real rules (FK
consistency, cycle detection, weather-gap analysis) cannot be expressed
as one-line expressions without inventing a half-baked language. If a
rule wants data-driven thresholds, add a ``params`` field and pass it to
the check function — do not invent an expression parser.

Two fields point outside the rule:

* ``references``: citation handles only, the ``<id>`` the LLM may cite
  as ``[doc:<id>]`` (``io:parameters.bsn:surq-lag``, ``moriasi_2015``).
  Validated against the same pattern the response formatter extracts
  citations with, so every reference is citable and checkable;
* ``sources``: upstream URLs (Editor changelog, Fortran source file)
  that back the rule. They travel on the finding and are shown as plain
  links; they are never citation handles.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from swatplus_ai.diagnostics.finding import REFERENCE_HANDLE_PATTERN, Severity

Stage = Literal["setup", "calibration", "evaluation"]

_HANDLE_RE: Final = re.compile(REFERENCE_HANDLE_PATTERN)
_CITATION_MARKER: Final = "doc:"
_URL_PREFIXES: Final = ("https://", "http://")


class Rule(BaseModel):
    """Declarative metadata for one diagnostic rule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    severity: Severity
    stage: tuple[Stage, ...] = Field(min_length=1)
    requires: tuple[str, ...] = ()
    check: str
    message: str
    references: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()

    @field_validator("references")
    @classmethod
    def _references_are_handles(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for ref in value:
            if not _HANDLE_RE.fullmatch(ref):
                raise ValueError(
                    f"reference {ref!r} is not a citation handle "
                    f"(allowed characters: {REFERENCE_HANDLE_PATTERN}); put URLs in 'sources'"
                )
            if ref.startswith(_CITATION_MARKER):
                raise ValueError(
                    f"reference {ref!r} starts with {_CITATION_MARKER!r}, which is citation "
                    f"syntax, not part of the handle; write {ref.removeprefix(_CITATION_MARKER)!r}"
                )
        return value

    @field_validator("sources")
    @classmethod
    def _sources_are_urls(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for url in value:
            if not url.startswith(_URL_PREFIXES) or any(ch.isspace() for ch in url):
                raise ValueError(f"source {url!r} is not an http(s) URL")
        return value

    @classmethod
    def load(cls, path: Path) -> Rule:
        """Parse ``path`` as a single-rule YAML document."""
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Rule file must contain a mapping: {path}")
        return cls.model_validate(raw)


__all__ = ["Rule", "Stage"]
