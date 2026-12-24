"""Each entry module imports on its own, in a fresh interpreter.

The parser imports the diagnostics package (drift records), so a check
that imports a parser module at runtime closes a cycle that only breaks
when a parser module is imported first: ``import
swatplus_studio.parser.txtinout`` raised ImportError while the test suite,
which had loaded the diagnostics first, passed. One interpreter per
module keeps every import order honest.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

# Where the parser / diagnostics cycle can start (each takes a few seconds).
_ENTRY_MODULES = (
    "swatplus_studio.parser._base",
    "swatplus_studio.parser.inputs.file_cio",
    "swatplus_studio.parser.txtinout",
    "swatplus_studio.diagnostics.checks.wx",
    "swatplus_studio.cli",
)


@pytest.mark.parametrize("module", _ENTRY_MODULES)
def test_module_imports_first(module: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
