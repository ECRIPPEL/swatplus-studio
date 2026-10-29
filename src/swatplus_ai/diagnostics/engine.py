"""Deterministic rule engine for SWAT+ project diagnostics.

:class:`DiagnosticEngine` glues the declarative half (YAML-loaded
:class:`~swatplus_ai.diagnostics.rule.Rule` objects) to the imperative
half (Python check functions registered in
:mod:`swatplus_ai.diagnostics.registry`). Callers hand it a parsed
:class:`~swatplus_ai.parser.txtinout.TxtInOutProject` and a pipeline
stage (``"setup"``, ``"calibration"``, ``"evaluation"``) — the engine
filters rules by stage, skips any whose ``requires`` attrs are missing
on the project (so rules keyed on output files are no-ops until a
simulation has been run), runs each check function, and wraps each
:class:`~swatplus_ai.diagnostics.registry.CheckResult` into a
:class:`~swatplus_ai.diagnostics.finding.Finding`.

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
"""

from __future__ import annotations

import difflib
import time
import types
import typing
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from swatplus_ai import telemetry
from swatplus_ai.diagnostics.finding import Finding
from swatplus_ai.diagnostics.registry import CheckResult, get_check
from swatplus_ai.diagnostics.rule import Rule

if TYPE_CHECKING:
    from swatplus_ai.parser.txtinout import TxtInOutProject

_MISSING = object()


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

    The parser imports :mod:`swatplus_ai.diagnostics.drift`, so importing
    it at module load would be circular.
    """
    from swatplus_ai.parser.txtinout import TxtInOutProject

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


def _to_finding(rule: Rule, result: CheckResult) -> Finding:
    message = rule.message.format_map(result.evidence)
    return Finding(
        id=rule.id,
        severity=result.severity if result.severity is not None else rule.severity,
        location=result.location,
        evidence=result.evidence,
        rule_ref=rule.id,
        message=message,
        references=rule.references,
        sources=rule.sources,
    )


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
        """Load rules shipped inside the installed package."""
        rules_dir = _builtin_rules_dir()
        if not rules_dir.is_dir():
            return cls(())
        loaded = [Rule.load(p) for p in sorted(rules_dir.glob("*.yaml"))]
        return cls(tuple(loaded))

    def run(self, project: TxtInOutProject, *, stage: str = "setup") -> list[Finding]:
        """Run every rule matching ``stage`` and collect their findings."""
        findings: list[Finding] = []
        for rule in self._rules:
            if stage not in rule.stage:
                continue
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
            fn = get_check(rule.check)
            t0 = time.perf_counter()
            result = fn(project)
            rule_findings: list[Finding] = []
            if result is not None:
                if isinstance(result, CheckResult):
                    rule_findings.append(_to_finding(rule, result))
                else:
                    rule_findings.extend(_to_finding(rule, r) for r in result)
            duration_ms = round((time.perf_counter() - t0) * 1000)
            # Emit per-finding events before the rule_evaluated summary so a
            # log reader sees N finding_emitted followed by one rule_evaluated.
            for finding in rule_findings:
                telemetry.emit(
                    "finding_emitted",
                    rule_id=rule.id,
                    severity=finding.severity,
                )
            telemetry.emit(
                "rule_evaluated",
                rule_id=rule.id,
                stage=stage,
                finding_count=len(rule_findings),
                duration_ms=duration_ms,
            )
            findings.extend(rule_findings)
        return findings


__all__ = ["DiagnosticEngine"]
