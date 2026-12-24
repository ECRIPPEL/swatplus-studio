"""A project's own choices about the rules: which are off, which thresholds it changed.

Kept in the project (``swatplus_studio_v1/app/settings/rules.json``), so they travel
with it and whoever opens it gets the same findings::

    {"disabled": ["wb.gw_ratio"], "thresholds": {"lu.cn": {"high": 97}}}

The rule files hold the defaults; these choices go over them. Any rule can
be turned off, the structural ones included (a modified SWAT+ build, a basin
that is unusual on purpose): the defaults are a starting point, not a
policy. A threshold a rule does not declare, or a value that is not a
finite number, is left out; a pair whose low limit would be above its high
one is refused when it is saved.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from swatplus_studio.diagnostics.rule import Rule
from swatplus_studio.project_state import project_settings_dir

SETTINGS_FILE: Final = "rules.json"


class RuleSettings(BaseModel):
    """The rules a project turned off and the thresholds it changed (rule id, name, value)."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    disabled: frozenset[str] = frozenset()
    thresholds: dict[str, dict[str, float]] = Field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.disabled and not any(self.thresholds.values())


def settings_path(folder: Path) -> Path:
    return project_settings_dir(folder) / SETTINGS_FILE


def read_rule_settings(folder: Path) -> RuleSettings:
    """The project's choices; none when the file is missing or cannot be read."""
    try:
        raw = json.loads(settings_path(folder).read_text(encoding="utf-8"))
        return RuleSettings.model_validate(raw)
    except (OSError, ValueError):
        return RuleSettings()


def write_rule_settings(folder: Path, settings: RuleSettings) -> None:
    """Keep the choices in one step (written aside, then renamed)."""
    path = settings_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "disabled": sorted(settings.disabled),
        "thresholds": {
            k: dict(sorted(v.items())) for k, v in sorted(settings.thresholds.items()) if v
        },
    }
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")
    os.replace(partial, path)


def values_in_force(rule: Rule, settings: RuleSettings) -> dict[str, float]:
    """The rule's thresholds: its defaults, with the project's valid changes over them."""
    values = rule.defaults
    for name, value in settings.thresholds.get(rule.id, {}).items():
        if name in values and isinstance(value, int | float) and math.isfinite(value):
            values[name] = float(value)
    return values


def _pairs(names: Iterable[str]) -> list[tuple[str, str]]:
    """The (low, high) threshold pairs among ``names``: ``low``/``high`` or ``x_low``/``x_high``."""
    found = []
    for name in names:
        if name == "low" or name.endswith("_low"):
            high = name[: -len("low")] + "high"
            if high in names:
                found.append((name, high))
    return found


def problems(rules: Iterable[Rule], settings: RuleSettings) -> list[str]:
    """Why ``settings`` cannot be kept: unknown rules or thresholds, a low limit above its high one."""
    by_id: Mapping[str, Rule] = {r.id: r for r in rules}
    found = [
        f"no rule {rule_id!r}" for rule_id in sorted(settings.disabled) if rule_id not in by_id
    ]
    for rule_id, changed in sorted(settings.thresholds.items()):
        rule = by_id.get(rule_id)
        if rule is None:
            found.append(f"no rule {rule_id!r}")
            continue
        for name, value in changed.items():
            if name not in rule.parameters:
                found.append(f"{rule_id} has no threshold {name!r}")
            elif not math.isfinite(value):
                found.append(f"{rule_id}: {name} must be a number")
        values = values_in_force(rule, settings)
        for low, high in _pairs(list(rule.parameters)):
            if values[low] > values[high]:
                found.append(
                    f"{rule_id}: {low} ({values[low]:g}) is above {high} ({values[high]:g})"
                )
    return found


def describe_changes(rules: Iterable[Rule], settings: RuleSettings) -> list[str]:
    """In words, what the project changed: the rules it turned off, the thresholds it moved."""
    lines: list[str] = []
    by_id = {r.id: r for r in rules}
    off = sorted(i for i in settings.disabled if i in by_id)
    if off:
        lines.append("Rules this project turned off (they do not run): " + ", ".join(off) + ".")
    moved = []
    for rule_id, changed in sorted(settings.thresholds.items()):
        rule = by_id.get(rule_id)
        if rule is None:
            continue
        values = values_in_force(rule, settings)
        for name in changed:
            if name in rule.parameters and values[name] != rule.parameters[name].value:
                unit = f" {rule.parameters[name].unit}" if rule.parameters[name].unit else ""
                moved.append(
                    f"{rule_id} {name} {values[name]:g}{unit} (default "
                    f"{rule.parameters[name].value:g})"
                )
    if moved:
        lines.append("Thresholds this project changed: " + "; ".join(moved) + ".")
    return lines


__all__ = [
    "SETTINGS_FILE",
    "RuleSettings",
    "describe_changes",
    "problems",
    "read_rule_settings",
    "settings_path",
    "values_in_force",
    "write_rule_settings",
]
