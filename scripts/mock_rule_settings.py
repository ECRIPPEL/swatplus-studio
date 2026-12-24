"""Write ``ui/src/mock/rule_settings.json``: the mock UI's Setup Check rules tab.

Usage:

    uv run python scripts/mock_rule_settings.py

The answer of ``GET /api/rules/settings`` for a project without choices,
from the app's own server on a copy of the minimal test project: every
rule with its origin, category, caveat and thresholds.
``tests/api/test_server_rule_settings.py`` checks that the committed file
is what this script writes.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from swatplus_studio.api.server import create_app  # noqa: E402

MINIMAL = _REPO_ROOT / "tests" / "fixtures" / "txtinout_minimal"
TARGET = _REPO_ROOT / "ui" / "src" / "mock" / "rule_settings.json"


def render() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(shutil.copytree(MINIMAL, Path(tmp) / "TxtInOut"))
        view = TestClient(create_app(project)).get("/api/rules/settings").json()
    return json.dumps(view, indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    TARGET.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(_REPO_ROOT)}")
