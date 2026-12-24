"""Tests for the About facts and the rule catalog (``swatplus_studio.api.resources``)."""

from __future__ import annotations

from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.api.resources import about, rule_catalog
from swatplus_studio.diagnostics.engine import DiagnosticEngine


def test_about_names_the_project() -> None:
    facts = about()
    assert facts["name"] == "SWAT+ Studio"
    assert facts["repository"].startswith("https://github.com/")
    assert facts["issues"] == facts["repository"] + "/issues"
    assert facts["version"] != "0+unknown"  # an unknown version is left out, not shown


def test_the_catalog_lists_every_built_in_rule_in_plain_words() -> None:
    catalog = rule_catalog()
    assert [r["id"] for r in catalog] != []
    assert {r["id"] for r in catalog} == {r.id for r in DiagnosticEngine.from_builtin_rules().rules}
    stages = [r["stages"][0] for r in catalog]
    assert stages == sorted(stages, key=["setup", "calibration", "evaluation"].index)
    for rule in catalog:
        assert rule["description"], rule["id"]
        assert "``" not in rule["description"] and ":func:" not in rule["description"]
        assert not rule["description"].startswith("Editor:")
    ported = next(r for r in catalog if r["id"] == "wb.surq_vs_cn")
    assert ported["origin"] == "SWAT+ Editor model check"
    assert ported["description"].startswith("Surface runoff")


def test_both_answer_before_a_project_is_open() -> None:
    client = TestClient(server.create_app(None))
    assert client.get("/api/about").json()["name"] == "SWAT+ Studio"
    rules = client.get("/api/rules").json()
    assert len(rules) == len(rule_catalog())
