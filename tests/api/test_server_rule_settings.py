"""``/api/rules/settings``: every rule with the open project's choices, and saving them."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server

MINIMAL = Path(__file__).parent.parent / "fixtures" / "txtinout_minimal"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(MINIMAL, tmp_path / "TxtInOut"))


def _rule(view: dict, rule_id: str) -> dict:  # type: ignore[type-arg]
    return next(r for r in view["rules"] if r["id"] == rule_id)


def test_every_rule_with_its_origin_category_and_thresholds(project: Path) -> None:
    view = TestClient(server.create_app(project)).get("/api/rules/settings").json()
    assert view["changed"] is False
    assert len(view["rules"]) == 87
    gw = _rule(view, "wb.gw_ratio")
    assert (gw["origin"], gw["originLabel"]) == (
        "swatplus_check_editor_original",
        "SWAT+ Editor model check",
    )
    assert (gw["category"], gw["categoryLabel"]) == ("empirical_screening", "Empirical screening")
    assert gw["enabled"] is True and "karst" in gw["caveat"]
    assert [(p["name"], p["default"], p["value"]) for p in gw["parameters"]] == [
        ("low", 0.22, 0.22),
        ("high", 0.69, 0.69),
    ]
    files = _rule(view, "setup.files_present")
    assert (files["origin"], files["parameters"]) == ("swatplus_studio", [])


def test_choices_are_kept_in_the_project(project: Path) -> None:
    client = TestClient(server.create_app(project))
    body = {
        "disabled": ["setup.files_present"],
        "thresholds": {"wb.gw_ratio": {"low": 0.1, "high": 0.69}},
    }
    view = client.post("/api/rules/settings", json=body).json()
    assert view["changed"] is True
    assert _rule(view, "setup.files_present")["enabled"] is False
    assert [p["value"] for p in _rule(view, "wb.gw_ratio")["parameters"]] == [0.1, 0.69]
    kept = json.loads(
        (project / "swatplus_studio_v1/app/settings/rules.json").read_text(encoding="utf-8")
    )
    # A threshold left at its default is not kept.
    assert kept == {
        "disabled": ["setup.files_present"],
        "thresholds": {"wb.gw_ratio": {"low": 0.1}},
    }
    # Back to the defaults.
    view = client.post("/api/rules/settings", json={"disabled": [], "thresholds": {}}).json()
    assert view["changed"] is False


def test_choices_that_cannot_be_kept_are_refused(project: Path) -> None:
    client = TestClient(server.create_app(project))
    above = client.post("/api/rules/settings", json={"thresholds": {"wb.gw_ratio": {"low": 0.9}}})
    assert above.status_code == 422
    assert "low (0.9) is above high (0.69)" in above.json()["detail"]
    unknown = client.post("/api/rules/settings", json={"disabled": ["no.such_rule"]})
    assert unknown.status_code == 422
    assert not (project / "swatplus_studio_v1/app/settings/rules.json").exists()


def test_without_a_project_there_are_no_choices() -> None:
    response = TestClient(server.create_app(None)).get("/api/rules/settings")
    assert response.status_code == 409


def test_the_mock_fixture_is_what_the_script_writes() -> None:
    import importlib.util

    script = Path(__file__).parents[2] / "scripts" / "mock_rule_settings.py"
    spec = importlib.util.spec_from_file_location("mock_rule_settings", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = (Path(__file__).parents[2] / "ui/src/mock/rule_settings.json").read_text(
        encoding="utf-8"
    )
    assert committed == module.render(), "run: uv run python scripts/mock_rule_settings.py"
