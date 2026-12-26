"""Tests for ``/api/balance`` and ``/api/balance/options``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.server as server
from swatplus_studio.api.models import BalanceOptionsVM, BalanceViewVM
from swatplus_studio.parser.outputs import OutputsNamespace

MINIMAL = Path(__file__).parents[1] / "fixtures" / "txtinout_minimal"
MOCK = Path(__file__).parents[2] / "ui" / "src" / "mock" / "balance.json"


def test_options_list_the_subbasins_and_hrus() -> None:
    res = TestClient(server.create_app(MINIMAL)).get("/api/balance/options")
    assert res.status_code == 200
    body = res.json()
    assert [s["id"] for s in body["subbasins"]] == ["0"]
    assert [(h["id"], h["landUse"], h["subbasin"]) for h in body["hrus"]] == [
        ("hru00001", "frse", 0),
        ("hru00002", "corn", 0),
    ]


def test_a_balance_per_scope() -> None:
    client = TestClient(server.create_app(MINIMAL))
    basin = client.get("/api/balance").json()
    assert basin["scope"] == "basin" and basin["hrus"] == 2
    assert basin["water"]["aquifer"] is not None
    assert set(basin["water"]) >= {"precip", "surfaceRunoff", "waterYield"}
    assert basin["carbonModel"] == 0
    hru = client.get("/api/balance", params={"scope": "hru", "id": "hru00001"}).json()
    assert hru["label"] == "hru00001" and hru["water"]["aquifer"] is None
    sub = client.get("/api/balance", params={"scope": "subbasin", "id": "0"})
    assert sub.status_code == 200
    BalanceViewVM.model_validate(sub.json())


def test_a_model_balance_is_not_available_yet() -> None:
    client = TestClient(server.create_app(MINIMAL))
    res = client.get("/api/balance", params={"source": "calibrated-v1"})
    assert res.status_code == 501
    assert "not available yet" in res.json()["detail"]
    assert client.get("/api/balance", params={"source": "last"}).status_code == 200


def test_an_unknown_hru_is_a_404() -> None:
    res = TestClient(server.create_app(MINIMAL)).get(
        "/api/balance", params={"scope": "hru", "id": "hru00099"}
    )
    assert res.status_code == 404
    assert "hru00099" in res.json()["detail"]


def test_without_hru_outputs_the_routes_say_what_they_need(monkeypatch: pytest.MonkeyPatch) -> None:
    real = server.TxtInOutProject.read

    def read_without_outputs(path: Path, **kwargs: Any) -> object:
        project = real(path, **kwargs)
        return project.model_copy(update={"outputs": OutputsNamespace(folder=project.folder)})

    monkeypatch.setattr(server.TxtInOutProject, "read", staticmethod(read_without_outputs))
    client = TestClient(server.create_app(MINIMAL))
    for path in ("/api/balance", "/api/balance/options"):
        res = client.get(path)
        assert res.status_code == 501
        assert "hru_wb_aa" in res.json()["detail"]


def test_the_ui_mock_follows_the_wire_contract() -> None:
    data = json.loads(MOCK.read_text(encoding="utf-8"))
    BalanceOptionsVM.model_validate({"subbasins": data["subbasins"], "hrus": data["hrus"]})
    for view in data["views"].values():
        BalanceViewVM.model_validate(view)
    assert {"basin:basin"} <= set(data["views"])
