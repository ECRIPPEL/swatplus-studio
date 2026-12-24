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
as one-line expressions without inventing a half-baked language. A rule
that tests a value against limits declares them in ``parameters`` (each
with its default, unit and label); the engine hands the values in force
to the check (:func:`~swatplus_studio.diagnostics.registry.threshold`), and a
project may change them or turn the rule off
(:mod:`swatplus_studio.diagnostics.rule_settings`). Only thresholds go there:
the constants of a formula and how many rows a finding names stay in the
check's code.

Three fields describe the rule for the screens and the assistant:

* ``origin``: who made it. ``swatplus_check_editor_original`` for the
  rules that reproduce the SWAT+ Editor's model check (its tests and its
  texts, as the Editor has them), ``swatplus_studio`` for this app's own;
* ``category``: the kind of evidence, independent of the severity;
* ``caveat``: what a finding of the rule does not tell, in a sentence.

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

from swatplus_studio.diagnostics.finding import REFERENCE_HANDLE_PATTERN, Severity

Stage = Literal["setup", "calibration", "evaluation"]

Origin = Literal["swatplus_check_editor_original", "swatplus_studio"]

Category = Literal[
    "structural",  # the files and their references hold together
    "numerical",  # SWAT+ reads the values as written
    "physical",  # physical limits and conservation of mass
    "empirical_screening",  # ranges from the literature or the Editor
    "observational",  # comparison with measured data
    "characterization",  # an objective description of the model
    "calibration_diagnostics",  # how the calibration process behaves
    "run_configuration",  # the user's choices for a run, with known consequences
]

CATEGORY_LABELS: Final[dict[str, str]] = {
    "structural": "Structural consistency",
    "numerical": "Numerical consistency",
    "physical": "Physical consistency",
    "empirical_screening": "Empirical screening",
    "observational": "Observational consistency",
    "characterization": "Model characterization",
    "calibration_diagnostics": "Calibration diagnostics",
    "run_configuration": "Run configuration",
}

ORIGIN_LABELS: Final[dict[str, str]] = {
    "swatplus_check_editor_original": "SWAT+ Editor model check",
    "swatplus_studio": "SWAT+ Studio",
}


class Threshold(BaseModel):
    """One limit a rule tests a value against: its default, unit and label."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: float
    unit: str = ""
    label: str = ""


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
    origin: Origin = "swatplus_studio"
    category: Category | None = None
    caveat: str | None = None
    parameters: dict[str, Threshold] = Field(default_factory=dict)

    @property
    def defaults(self) -> dict[str, float]:
        """The default value of each threshold."""
        return {name: p.value for name, p in self.parameters.items()}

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


__all__ = [
    "CATEGORY_LABELS",
    "ORIGIN_LABELS",
    "Category",
    "Origin",
    "Rule",
    "Stage",
    "Threshold",
]
