"""Smoke test for :mod:`scripts.gen_ts`.

This doesn't run ``json2ts`` (that's a node-side concern for the
``pnpm -C ui gen:types`` workflow). We just pin that the emitted JSON
Schema is well-formed, contains every view-model under ``$defs``, and
carries camelCase property keys — the invariants json2ts relies on.

``test_committed_schemas_ts_matches_the_models`` is the node-free drift
check: it regenerates the schema and compares every interface in the
committed ``ui/src/lib/schemas.ts`` against it (property names, optional
markers, and the TypeScript type of each scalar, enum and array field).
It catches a model change without a ``pnpm -C ui gen:types`` re-run; it
does not compare comments or formatting, which only json2ts can
reproduce byte-for-byte.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "gen_ts.py"
SCHEMAS_TS = REPO_ROOT / "ui" / "src" / "lib" / "schemas.ts"

_INTERFACE = re.compile(r"^export interface (\w+) \{\n(.*?)^\}", re.MULTILINE | re.DOTALL)
_PROPERTY = re.compile(r"^  (\w+)(\??): (.+);$", re.MULTILINE)
# A mapping field opens a block: ``  values: {`` ... ``  };`` (json2ts wraps it).
_BLOCK_PROPERTY = re.compile(r"^  (\w+)(\??): \{$", re.MULTILINE)


def test_gen_ts_emits_every_view_model() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=True,
    )
    schema = json.loads(result.stdout)

    assert schema["$schema"].startswith("http://json-schema.org/")
    defs = schema["$defs"]
    assert set(defs.keys()) == {
        "AquiferBalanceVM",
        "AssistantInfoVM",
        "BalanceOptionVM",
        "BalanceOptionsVM",
        "BalanceViewVM",
        "CarbonBalanceVM",
        "LaiCurvesVM",
        "LaiLandUseVM",
        "LaiPlantVM",
        "LaiPointVM",
        "LandUseShareVM",
        "NitrogenBalanceVM",
        "PhosphorusBalanceVM",
        "WaterBalanceVM",
        "BlockParameterVM",
        "CalibrationBlockVM",
        "CalibrationGaugesVM",
        "CalibrationHydroPointVM",
        "CalibrationHydrographVM",
        "CalibrationRangeVM",
        "CalibrationRunVM",
        "CalibrationRunsVM",
        "CalibrationScoresVM",
        "CalibrationSettingsVM",
        "CalibrationStepVM",
        "CalibrationValidationVM",
        "CalibrationViewVM",
        "CalibrationWindowVM",
        "Citation",
        "EtComparisonVM",
        "EtImportVM",
        "EtLsuVM",
        "EtPointVM",
        "EtSeriesListVM",
        "EtSeriesVM",
        "FindingVM",
        "GaugeFitVM",
        "HydrographPointVM",
        "LanduseSlice",
        "ProjectMeta",
        "RuleSettingVM",
        "RuleSettingsVM",
        "SensitivityBlockVM",
        "SensitivitySettingsVM",
        "SetupCheckStatusVM",
        "SubprojectVM",
        "ThresholdVM",
    }


def test_gen_ts_emits_camel_case_properties() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=True,
    )
    schema = json.loads(result.stdout)

    project_props = schema["$defs"]["ProjectMeta"]["properties"]
    assert "warmupYears" in project_props
    assert "outletLat" in project_props
    assert "readyToRun" in project_props
    assert "warmup_years" not in project_props

    landuse_props = schema["$defs"]["LanduseSlice"]["properties"]
    assert "className" in landuse_props
    assert "areaKm2" in landuse_props


def test_gen_ts_properties_have_no_titles() -> None:
    """json2ts turns property ``title`` values into noisy type aliases;
    :func:`scripts.gen_ts._strip_property_titles` removes them. Guard
    that stripping so a future pydantic version re-adding titles by
    default is caught here rather than in a generated TS diff."""
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=True,
    )
    schema = json.loads(result.stdout)

    for name, def_ in schema["$defs"].items():
        for prop_name, prop in def_.get("properties", {}).items():
            assert "title" not in prop, (
                f"{name}.{prop_name} leaked a 'title' — would clutter schemas.ts"
            )


def _ts_type(prop: dict[str, Any]) -> str | None:
    """TypeScript type json2ts emits for ``prop``; ``None`` when not modelled here."""
    if "enum" in prop:
        return " | ".join(json.dumps(v) for v in prop["enum"])
    if "const" in prop:  # a one-value Literal, such as a union's discriminator
        return json.dumps(prop["const"])
    kind = prop.get("type")
    if kind == "string":
        return "string"
    if kind in ("integer", "number"):
        return "number"
    if kind == "boolean":
        return "boolean"
    if kind == "array":
        ref = prop.get("items", {}).get("$ref", "")
        if ref.startswith("#/$defs/"):
            return f"{ref.removeprefix('#/$defs/')}[]"
    return None


def _committed_interfaces() -> dict[str, dict[str, tuple[bool, str]]]:
    text = SCHEMAS_TS.read_text(encoding="utf-8").replace("\r\n", "\n")
    return {
        name: {
            **{prop: (optional == "?", ts) for prop, optional, ts in _PROPERTY.findall(body)},
            **{
                prop: (optional == "?", "{...}") for prop, optional in _BLOCK_PROPERTY.findall(body)
            },
        }
        for name, body in _INTERFACE.findall(text)
    }


def test_committed_schemas_ts_matches_the_models() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=True,
    )
    defs = json.loads(result.stdout)["$defs"]
    committed = _committed_interfaces()
    hint = "ui/src/lib/schemas.ts is stale; run `pnpm -C ui gen:types`"

    for model, schema in defs.items():
        assert model in committed, f"{model}: missing interface. {hint}"
        expected_props = schema.get("properties", {})
        required = set(schema.get("required", []))
        actual = committed[model]
        assert set(actual) == set(expected_props), (
            f"{model}: properties differ "
            f"(models only: {sorted(set(expected_props) - set(actual))}, "
            f"schemas.ts only: {sorted(set(actual) - set(expected_props))}). {hint}"
        )
        for prop, prop_schema in expected_props.items():
            optional, ts = actual[prop]
            assert optional == (prop not in required), f"{model}.{prop}: optionality. {hint}"
            expected_ts = _ts_type(prop_schema)
            if expected_ts is not None:
                assert ts == expected_ts, f"{model}.{prop}: {ts!r} != {expected_ts!r}. {hint}"
