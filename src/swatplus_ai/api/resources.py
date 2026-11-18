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

from swatplus_ai import __version__
from swatplus_ai.diagnostics.engine import DiagnosticEngine
from swatplus_ai.diagnostics.registry import get_check

__all__ = ["about", "rule_catalog"]

REPOSITORY: Final = "https://github.com/ECRIPPEL/swatplus-ai"
_UNKNOWN_VERSION: Final = "0+unknown"  # a source tree that was never installed
_STAGES: Final = ("setup", "calibration", "evaluation")
_EDITOR_PREFIX: Final = "Editor:"
_ROLE: Final = re.compile(r":[a-z]+:`~?([^`]+)`")  # :func:`~pkg.name` -> pkg.name


def about() -> dict[str, Any]:
    """The facts of the "About" window."""
    return {
        "name": "SWAT+ai",
        "version": None if __version__ == _UNKNOWN_VERSION else __version__,
        "description": (
            "Calibration and analysis of SWAT+ models: setup check, sensitivity analysis, calibration and evaluation."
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


def rule_catalog() -> list[dict[str, Any]]:
    """Every built-in rule, by stage (setup, calibration, evaluation) and id."""
    rules: list[dict[str, Any]] = []
    for rule in DiagnosticEngine.from_builtin_rules().rules:
        doc = inspect.getdoc(get_check(rule.check)) or ""
        description = _plain(doc.split("\n\n")[0])
        # Ports of the SWAT+ Editor's model check say so at the start of their docstring.
        editor = description.startswith(_EDITOR_PREFIX)
        if editor:
            description = description[len(_EDITOR_PREFIX) :].strip()
            description = description[:1].upper() + description[1:]
        rules.append(
            {
                "id": rule.id,
                "severity": rule.severity,
                "stages": list(rule.stage),
                "description": description,
                "origin": "SWAT+ Editor model check" if editor else None,
                "sources": list(rule.sources),
            }
        )
    rules.sort(key=lambda r: (min(_STAGES.index(s) for s in r["stages"]), r["id"]))
    return rules
