"""What the app says about itself: the "About" window and the rule catalog.

Both are independent of the open project, so the UI can show them before
one is opened:

* :func:`about` (``GET /api/about``): the installed version, the Python
  it runs on, and the project's own facts (repository, licence, author);
* :func:`rule_catalog` (``GET /api/rules``): every diagnostic rule shipped
  with the package, with the stage it runs at, its severity and one
  sentence on what it checks (the first paragraph of the check function's
  docstring), plus the upstream sources that back it.
"""

from __future__ import annotations

import inspect
import platform
import re
from typing import Any, Final

from swatplus_studio import __version__
from swatplus_studio.diagnostics.engine import DiagnosticEngine
from swatplus_studio.diagnostics.registry import get_check
from swatplus_studio.diagnostics.rule import CATEGORY_LABELS, ORIGIN_LABELS, Rule

__all__ = ["about", "rule_catalog"]

REPOSITORY: Final = "https://github.com/ECRIPPEL/swatplus-studio"
_UNKNOWN_VERSION: Final = "0+unknown"  # a source tree that was never installed
_STAGES: Final = ("setup", "calibration", "evaluation")
_EDITOR_PREFIX: Final = "Editor:"
_ROLE: Final = re.compile(r":[a-z]+:`~?([^`]+)`")  # :func:`~pkg.name` -> pkg.name


def about() -> dict[str, Any]:
    """The facts of the "About" window."""
    return {
        "name": "SWAT+ Studio",
        "version": None if __version__ == _UNKNOWN_VERSION else __version__,
        "description": (
            "Calibration and analysis of SWAT+ models: Setup check, Sensitivity analysis, Calibration, Evaluation and LLM-Assisted Diagnostics."
        ),
        "status": "Alpha: expect changes between versions.",
        "author": "Elzon Rippel",
        "license": "MIT",
        "repository": REPOSITORY,
        "issues": f"{REPOSITORY}/issues",
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()}",
    }


def _plain(text: str) -> str:
    """A docstring paragraph as one plain sentence (no reST roles or literal marks)."""
    text = _ROLE.sub(r"\1", " ".join(text.split()))
    return text.replace("``", "")


def rule_description(rule: Rule) -> str:
    """What the rule checks, in one sentence: the first paragraph of its check's docstring."""
    doc = inspect.getdoc(get_check(rule.check)) or ""
    description = _plain(doc.split("\n\n")[0])
    # Ports of the SWAT+ Editor's model check say so at the start of their docstring.
    if description.startswith(_EDITOR_PREFIX):
        description = description[len(_EDITOR_PREFIX) :].strip()
        description = description[:1].upper() + description[1:]
    return description


def rule_catalog() -> list[dict[str, Any]]:
    """Every built-in rule, by stage (setup, calibration, evaluation) and id."""
    rules: list[dict[str, Any]] = []
    for rule in DiagnosticEngine.from_builtin_rules().rules:
        editor = rule.origin == "swatplus_check_editor_original"
        rules.append(
            {
                "id": rule.id,
                "severity": rule.severity,
                "stages": list(rule.stage),
                "description": rule_description(rule),
                "origin": ORIGIN_LABELS[rule.origin] if editor else None,
                "category": CATEGORY_LABELS.get(rule.category or "", None),
                "sources": list(rule.sources),
            }
        )
    rules.sort(key=lambda r: (min(_STAGES.index(s) for s in r["stages"]), r["id"]))
    return rules
