"""Deterministic rule engine for SWAT+ project diagnostics.

:class:`DiagnosticEngine` glues the declarative half (YAML-loaded
:class:`~swatplus_studio.diagnostics.rule.Rule` objects) to the imperative
half (Python check functions registered in
:mod:`swatplus_studio.diagnostics.registry`). Callers hand it a parsed
:class:`~swatplus_studio.parser.txtinout.TxtInOutProject` and a pipeline
stage (``"setup"``, ``"calibration"``, ``"evaluation"``) — the engine
filters rules by stage, skips any whose ``requires`` attrs are missing
on the project (so rules keyed on output files are no-ops until a
simulation has been run), runs each check function, and wraps each
:class:`~swatplus_studio.diagnostics.registry.CheckResult` into a
:class:`~swatplus_studio.diagnostics.finding.Finding`.

``requires`` names resolve against both top-level project fields
(``time_sim``, ``print_prt`` …) and fields on the nested
``project.outputs`` namespace (``basin_wb_aa``, ``channel_sd_aa`` …),
so YAML authors can use either flat or nested names without worrying
which namespace a parser landed in. Dotted forms (``outputs.basin_wb_aa``)
are also accepted and walked attribute-by-attribute, so rules that want
to be explicit about where a dependency lives can be.

**Fail-loud at construction:** if any rule references a check name that
isn't in the registry, any rule id is duplicated across files, or a
``requires`` entry names an attribute that does not exist on the parsed
project (a typo would otherwise skip the rule forever),
:meth:`DiagnosticEngine.from_directory` /
:meth:`DiagnosticEngine.from_builtin_rules` raise immediately;
misconfiguration never silently produces an empty report.

**Isolated at run time:** a check function that raises, or a message
template whose placeholder the check's evidence does not fill, is a bug
in the tool, not in the analysed project. It must not abort the whole
report, so :meth:`DiagnosticEngine.run` catches it per rule, logs a
``rule_evaluated`` event carrying an ``error`` field, and reports one
internal-error finding for that rule in place of its results.

**Finding ids:** every finding gets ``<rule id>#<n>``, ``n`` counting
the rule's findings from 1 in emission order, so ids are unique within
a run and stable across runs of the same project. ``Finding.rule_ref``
keeps the bare rule id.
"""

from __future__ import annotations

import difflib
import logging
import time
import types
import typing
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from pydantic import BaseModel

from swatplus_studio import telemetry
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.diagnostics.registry import CheckResult, get_check, thresholds_in_force
from swatplus_studio.diagnostics.rule import Rule, Stage
from swatplus_studio.diagnostics.rule_settings import (
    RuleSettings,
    read_rule_settings,
    values_in_force,
)

if TYPE_CHECKING:
    from swatplus_studio.parser.txtinout import Progress, TxtInOutProject

_LOG = logging.getLogger(__name__)

_MISSING = object()

INTERNAL_ERROR_KEY = "internal_error"
"""Evidence key set to ``True`` on a finding that reports a tool failure.

Such a finding says nothing about the project: the rule named in its
``rule_ref`` could not be evaluated.
"""


def _builtin_rules_dir() -> Path:
    """Locate the ``rules/`` directory shipped with the installed package."""
    return Path(__file__).resolve().parent / "rules"


def _unsatisfied(project: TxtInOutProject, attr: str) -> bool:
    """Return True when ``attr`` is absent or ``None`` on the project.

    Three resolution paths, tried in order: a dotted path walked
    attribute-by-attribute (``outputs.basin_wb_aa``); a top-level
    project field (``time_sim``); and — as a convenience so YAML can
    stay flat — the nested ``project.outputs`` namespace
    (``basin_wb_aa``). Using identity checks (``is None`` /
    ``is _MISSING``) rather than ``value in (None, ...)`` matters
    because some fields hold :class:`pandas.DataFrame`, whose
    ``__eq__`` would raise on a value-membership test.
    """
    if "." in attr:
        value: object = project
        for part in attr.split("."):
            value = getattr(value, part, _MISSING)
            if value is _MISSING or value is None:
                return True
        return False

    value = getattr(project, attr, _MISSING)
    if value is _MISSING:
        outputs = getattr(project, "outputs", None)
        if outputs is not None:
            value = getattr(outputs, attr, _MISSING)
    return value is None or value is _MISSING


def _class_of(annotation: object) -> type | None:
    """Return the class behind ``annotation``, unwrapping ``X | None``."""
    if isinstance(annotation, type):
        if issubclass(annotation, types.NoneType):
            return None
        return annotation
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        for arg in typing.get_args(annotation):
            found = _class_of(arg)
            if found is not None:
                return found
    return None


def _is_namespace(cls: type | None) -> bool:
    """True for classes whose attributes can be listed (pydantic models, dataclasses)."""
    return cls is not None and (issubclass(cls, BaseModel) or hasattr(cls, "__dataclass_fields__"))


@cache
def _attribute_names(cls: type) -> frozenset[str]:
    """Field and public property names that ``getattr`` resolves on ``cls`` instances."""
    names: set[str] = set(getattr(cls, "model_fields", {}))
    names.update(getattr(cls, "__dataclass_fields__", {}))
    for klass in cls.__mro__:
        if klass in (BaseModel, object):
            continue
        names.update(
            name
            for name, value in vars(klass).items()
            if isinstance(value, property) and not name.startswith("_")
        )
    return frozenset(names)


def _attribute_type(cls: type, name: str) -> type | None:
    """Class of attribute ``name`` on ``cls`` when it can be listed, else ``None``."""
    fields = getattr(cls, "model_fields", {})
    if name in fields:
        found = _class_of(fields[name].annotation)
    else:
        prop = getattr(cls, name, None)
        try:
            if isinstance(prop, property) and prop.fget is not None:
                found = _class_of(typing.get_type_hints(prop.fget).get("return"))
            else:
                found = _class_of(typing.get_type_hints(cls).get(name))
        except Exception:
            # Unresolvable forward reference: treat the type as unknown.
            return None
    return found if _is_namespace(found) else None


@cache
def _requirement_roots() -> tuple[type, type | None]:
    """``(TxtInOutProject, type of project.outputs)``, imported lazily.

    The parser imports :mod:`swatplus_studio.diagnostics.drift`, so importing
    it at module load would be circular.
    """
    from swatplus_studio.parser.txtinout import TxtInOutProject

    return TxtInOutProject, _attribute_type(TxtInOutProject, "outputs")


def _unknown_requirement(attr: str, known: frozenset[str], where: str) -> str:
    hint = difflib.get_close_matches(attr, sorted(known), n=1)
    suggestion = f"; did you mean {hint[0]!r}?" if hint else ""
    return f"{attr!r} is not an attribute of {where}{suggestion}"


def _requirement_problem(attr: str) -> str | None:
    """Explain why ``attr`` can never resolve on a parsed project, or ``None`` if it can.

    Mirrors :func:`_unsatisfied`: dotted paths are walked attribute by
    attribute; flat names may live on the project or on
    ``project.outputs``. Segments below an attribute whose type cannot
    be listed (a DataFrame, say) are not checked.
    """
    project_cls, outputs_cls = _requirement_roots()
    if "." in attr:
        owner: type | None = project_cls
        for part in attr.split("."):
            if owner is None:
                return None
            names = _attribute_names(owner)
            if part not in names:
                return _unknown_requirement(part, names, owner.__name__)
            owner = _attribute_type(owner, part)
        return None
    if outputs_cls is None:
        # The outputs namespace cannot be listed, so a flat name may still
        # live there: accept rather than guess.
        return None
    known = _attribute_names(project_cls) | _attribute_names(outputs_cls)
    if attr in known:
        return None
    return _unknown_requirement(attr, known, f"{project_cls.__name__} or {outputs_cls.__name__}")


class MessageTemplateError(Exception):
    """A rule's message template could not be filled from a check's evidence."""


def _finding_id(rule_id: str, n: int) -> str:
    """Id of the ``n``-th (1-based) finding a rule emits in one run."""
    return f"{rule_id}#{n}"


def _render_message(rule: Rule, result: CheckResult) -> str:
    try:
        return rule.message.format_map(result.evidence)
    except KeyError as exc:
        raise MessageTemplateError(
            f"message placeholder {{{exc.args[0]}}} is not in the check's evidence"
        ) from exc


def _to_finding(rule: Rule, result: CheckResult, n: int) -> Finding:
    message = _render_message(rule, result)
    return Finding(
        id=_finding_id(rule.id, n),
        severity=result.severity if result.severity is not None else rule.severity,
        location=result.location,
        evidence=result.evidence,
        rule_ref=rule.id,
        message=message,
        references=rule.references,
        sources=rule.sources,
    )


def _describe_exception(exc: Exception) -> str:
    if isinstance(exc, MessageTemplateError):
        return f"rule message template: {exc}"
    message = str(exc).strip()
    name = type(exc).__name__
    return f"{name}: {message}" if message else name


def _internal_error_finding(rule: Rule, exc: Exception) -> Finding:
    """Stand-in finding for a rule whose evaluation raised ``exc``."""
    detail = _describe_exception(exc)
    return Finding(
        id=_finding_id(rule.id, 1),
        severity="error",
        location=None,
        evidence={INTERNAL_ERROR_KEY: True, "exception": type(exc).__name__, "detail": detail},
        rule_ref=rule.id,
        message=(
            f"Internal error in SWAT+ Studio: rule {rule.id} could not be evaluated ({detail}). "
            "This is a problem with the tool, not a problem found in your project; "
            "this rule's result is unknown. Please report it."
        ),
    )


def _evaluate(
    rule: Rule, project: TxtInOutProject, settings: RuleSettings | None = None
) -> list[Finding]:
    """Run ``rule``'s check on ``project`` and wrap every result into a finding.

    The check sees the rule's thresholds in force: its defaults, with the
    project's changes over them (``settings``).
    """
    values = values_in_force(rule, settings or RuleSettings())
    with thresholds_in_force(values):
        result = get_check(rule.check)(project)
    if result is None:
        return []
    results = [result] if isinstance(result, CheckResult) else result
    return [_to_finding(rule, r, n) for n, r in enumerate(results, start=1)]


class DiagnosticEngine:
    """Runs a fixed set of rules against parsed SWAT+ projects."""

    def __init__(self, rules: tuple[Rule, ...]) -> None:
        seen: set[str] = set()
        for rule in rules:
            if rule.id in seen:
                raise ValueError(f"Duplicate rule id: {rule.id!r}")
            seen.add(rule.id)
            # Fail loud now if the check name isn't registered.
            get_check(rule.check)
            # ...or if a ``requires`` entry can never resolve: the rule
            # would be skipped on every project without a word.
            for attr in rule.requires:
                problem = _requirement_problem(attr)
                if problem is not None:
                    raise ValueError(f"Rule {rule.id!r} has an invalid requires entry: {problem}")
        self._rules = rules

    @property
    def rules(self) -> tuple[Rule, ...]:
        return self._rules

    @classmethod
    def from_directory(cls, path: Path) -> DiagnosticEngine:
        """Load every ``*.yaml`` directly under ``path`` as a rule."""
        path = Path(path)
        if not path.is_dir():
            raise NotADirectoryError(f"Rule directory not found: {path}")
        loaded = [Rule.load(p) for p in sorted(path.glob("*.yaml"))]
        return cls(tuple(loaded))

    @classmethod
    def from_builtin_rules(cls) -> DiagnosticEngine:
        """Load rules shipped inside the installed package.

        A rule file this version cannot use (unreadable, or naming a check
        it does not register) is skipped with a warning: the app unzipped
        over an older one keeps the rule files that version had and this
        one dropped, and one of them must not stop every check.
        :meth:`from_directory` stays strict.
        """
        rules_dir = _builtin_rules_dir()
        if not rules_dir.is_dir():
            return cls(())
        loaded: list[Rule] = []
        for path in sorted(rules_dir.glob("*.yaml")):
            try:
                rule = Rule.load(path)
                get_check(rule.check)
            except (KeyError, ValueError, OSError, yaml.YAMLError) as exc:
                _LOG.warning(
                    "skipping the rule file %s, which this version cannot use: %s", path.name, exc
                )
                continue
            loaded.append(rule)
        return cls(tuple(loaded))

    def run(
        self,
        project: TxtInOutProject,
        *,
        stage: Stage = "setup",
        progress: Progress | None = None,
        settings: RuleSettings | None = None,
    ) -> list[Finding]:
        """Run every rule matching ``stage`` and collect their findings.

        ``settings`` are the project's choices about the rules (those it
        turned off, the thresholds it changed); without them they are read
        from the project's folder (``swatplus_studio_v1/app/settings/rules.json``).

        A rule whose check raises, or whose message template cannot be
        filled, yields one internal-error finding instead of its results
        (see :func:`_internal_error_finding`); the other rules still run.
        ``progress(done, total, rule_id)`` is called before each rule of
        the stage.
        """
        findings: list[Finding] = []
        if settings is None:
            settings = read_rule_settings(project.folder)
        staged = [
            rule for rule in self._rules if stage in rule.stage and rule.id not in settings.disabled
        ]
        for i, rule in enumerate(staged):
            if progress is not None:
                progress(i, len(staged), rule.id)
            if any(_unsatisfied(project, attr) for attr in rule.requires):
                telemetry.emit(
                    "rule_evaluated",
                    rule_id=rule.id,
                    stage=stage,
                    finding_count=0,
                    duration_ms=0,
                    skipped=True,
                )
                continue
            t0 = time.perf_counter()
            error: str | None = None
            try:
                rule_findings = _evaluate(rule, project, settings)
            except Exception as exc:
                # Deliberately broad: whatever a check does wrong, the
                # other rules' findings must still reach the user.
                _LOG.debug("rule %s failed during evaluation", rule.id, exc_info=True)
                error = type(exc).__name__
                rule_findings = [_internal_error_finding(rule, exc)]
            duration_ms = round((time.perf_counter() - t0) * 1000)
            # Emit per-finding events before the rule_evaluated summary so a
            # log reader sees N finding_emitted followed by one rule_evaluated.
            for finding in rule_findings:
                telemetry.emit(
                    "finding_emitted",
                    rule_id=rule.id,
                    severity=finding.severity,
                )
            extra = {"error": error} if error is not None else {}
            telemetry.emit(
                "rule_evaluated",
                rule_id=rule.id,
                stage=stage,
                finding_count=len(rule_findings),
                duration_ms=duration_ms,
                **extra,
            )
            findings.extend(rule_findings)
        return findings


__all__ = ["INTERNAL_ERROR_KEY", "DiagnosticEngine"]
