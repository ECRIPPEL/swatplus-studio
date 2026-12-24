"""SWAT+ai (the assistant) never depends on SWAT+ Studio; what they share stays equal."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import get_args

import swatplus_ai

# The assistant's package as installed (from its own repository).
AI_PACKAGE = Path(swatplus_ai.__file__).parent


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def test_the_assistant_never_imports_the_studio() -> None:
    """The harness gets what it needs from its host (its own repository checks it too)."""
    files = sorted(AI_PACKAGE.rglob("*.py"))
    assert files, "the swatplus_ai package is where it should be"
    offenders = {
        str(path.relative_to(AI_PACKAGE)): sorted(
            m for m in _imported_modules(path) if m.split(".")[0] == "swatplus_studio"
        )
        for path in files
    }
    assert {k: v for k, v in offenders.items() if v} == {}


def test_the_finding_constants_are_the_same_on_both_sides() -> None:
    import swatplus_ai.findings as ai

    import swatplus_studio.diagnostics.engine as engine
    import swatplus_studio.diagnostics.finding as studio

    assert ai.INTERNAL_ERROR_KEY == engine.INTERNAL_ERROR_KEY
    assert ai.REFERENCE_HANDLE_PATTERN == studio.REFERENCE_HANDLE_PATTERN
    assert set(get_args(ai.Severity)) == set(get_args(studio.Severity))


def test_a_studio_finding_is_what_the_assistant_reads() -> None:
    from swatplus_ai.findings import FindingLike

    from swatplus_studio.diagnostics.finding import Finding

    finding: FindingLike = Finding(
        id="x:1", severity="warning", location=None, evidence={}, rule_ref="x", message="m"
    )
    assert (finding.rule_ref, finding.severity, tuple(finding.references)) == ("x", "warning", ())
