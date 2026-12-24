"""The AI the app answers with, through the API: chosen by the user, never swapped.

Signing out of ChatGPT or removing the key in use turns the AI off: no
question goes to another saved provider until the user chooses it. Nothing
here reaches a provider: the network is blocked for the whole suite, the
keys live in the suite's in-memory store and OpenAI's answers are faked.
"""

from __future__ import annotations

import asyncio
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import swatplus_studio.api.assistant_routes as assistant_routes
import swatplus_studio.api.server as server
from swatplus_studio.llm import credentials
from swatplus_studio.llm.backends import chatgpt
from swatplus_studio.llm.interface import LLMError
from swatplus_studio.llm.tokens import MemoryTokenStore

MINIMAL = Path(__file__).parent.parent / "fixtures" / "txtinout_minimal"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return Path(shutil.copytree(MINIMAL, tmp_path / "TxtInOut"))


def _app(project: Path) -> TestClient:
    return TestClient(server.create_app(project, backend=credentials.stored_backend()))


def _session() -> chatgpt.ChatGPTSession:
    return chatgpt.ChatGPTSession(
        client_id="oaiapp_test", access_token="access", refresh_token="refresh", id_token="id",
        expires_at=time.time() + 3600, scope=chatgpt.SCOPE, subject="user-1",
        email="someone@example.org", model="gpt-plan", saved_at=time.time(),
    )  # fmt: skip


def _ask(client: TestClient) -> Any:
    return client.post("/api/assistant", json={"text": "hello", "mode": "free"})


def test_removing_the_key_in_use_turns_the_ai_off(project: Path) -> None:
    client = _app(project)
    client.post("/api/assistant/key", json={"provider": "anthropic", "key": "sk-ant-aaaaaaaa"})
    info = client.post(
        "/api/assistant/key", json={"provider": "openai", "key": "sk-oooooooo"}
    ).json()
    assert (info["provider"], info["choice"], info["use"]) == ("openai", "openai", "api_key")
    assert info["saved"] == ["anthropic", "openai"]

    info = client.post("/api/assistant/key", json={"provider": "openai", "key": None}).json()
    assert info["connected"] is False and info["choice"] == "off"
    assert info["saved"] == ["anthropic"], "the other key stays saved"
    assert _ask(client).status_code == 501, "no question goes to Anthropic"
    assert credentials.stored_backend() is None, "nor after a restart"


def test_removing_another_key_leaves_the_ai_as_it_is(project: Path) -> None:
    client = _app(project)
    client.post("/api/assistant/key", json={"provider": "anthropic", "key": "sk-ant-aaaaaaaa"})
    client.post("/api/assistant/key", json={"provider": "openai", "key": "sk-oooooooo"})
    info = client.post("/api/assistant/key", json={"provider": "anthropic", "key": None}).json()
    assert (info["provider"], info["choice"]) == ("openai", "openai")


def test_a_saved_credential_is_chosen_without_typing_it_again(
    project: Path, memory_token_store: MemoryTokenStore
) -> None:
    memory_token_store.set(credentials.key_name("anthropic"), "sk-ant-aaaaaaaa")
    credentials.choose(credentials.OFF)
    client = _app(project)
    assert client.get("/api/assistant").json()["connected"] is False
    info = client.post("/api/assistant/provider", json={"provider": "anthropic"}).json()
    assert (info["provider"], info["choice"]) == ("anthropic", "anthropic")
    assert "sk-ant" not in str(info)
    off = client.post("/api/assistant/provider", json={"provider": "off"}).json()
    assert (off["connected"], off["choice"]) == (False, "off")
    missing = client.post("/api/assistant/provider", json={"provider": "chatgpt"})
    assert missing.status_code == 409
    assert client.post("/api/assistant/provider", json={"provider": "gemini"}).status_code == 422


def test_signing_out_of_chatgpt_never_moves_to_a_saved_key(
    project: Path, memory_token_store: MemoryTokenStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory_token_store.set(credentials.key_name("anthropic"), "sk-ant-aaaaaaaa")
    chatgpt.SessionStore().save(_session())
    credentials.choose(credentials.CHATGPT)
    client = _app(project)
    info = client.get("/api/assistant").json()
    assert (info["provider"], info["use"]) == ("chatgpt", "plan")
    assert info["chatgptAccount"] == "someone@example.org"

    async def unconfirmed(store: chatgpt.SessionStore, *, client: Any) -> bool:
        store.clear()
        return False

    monkeypatch.setattr(assistant_routes.chatgpt, "sign_out", unconfirmed)
    out = client.post("/api/assistant/chatgpt/sign-out", json={}).json()
    assert out["connected"] is False and out["choice"] == "off"
    assert out["signOut"] == {"revoked": False}
    assert out["saved"] == ["anthropic"]
    assert _ask(client).status_code == 501, "no question goes to Anthropic"
    assert credentials.stored_backend() is None, "nor after a restart"


def test_a_sign_in_chooses_chatgpt(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_sign_in(store: chatgpt.SessionStore, **kwargs: Any) -> chatgpt.ChatGPTSession:
        seen.update(kwargs)
        store.save(_session())
        return _session()

    monkeypatch.setattr(assistant_routes.chatgpt, "sign_in", fake_sign_in)
    client = _app(project)
    info = client.post("/api/assistant/chatgpt/sign-in", json={"newAccount": True}).json()
    assert (info["provider"], info["choice"]) == ("chatgpt", "chatgpt")
    assert seen["new_account"] is True


def test_cancel_stops_a_sign_in_that_waits(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    waiting = threading.Event()

    async def fake_sign_in(store: chatgpt.SessionStore, **kwargs: Any) -> chatgpt.ChatGPTSession:
        cancel: threading.Event = kwargs["cancel"]
        waiting.set()
        for _ in range(200):
            if cancel.is_set():
                raise chatgpt.SignInCancelled("the ChatGPT sign-in was cancelled")
            await asyncio.sleep(0.02)
        raise AssertionError("not cancelled")

    monkeypatch.setattr(assistant_routes.chatgpt, "sign_in", fake_sign_in)
    client = _app(project)
    answers: list[Any] = []
    thread = threading.Thread(
        target=lambda: answers.append(client.post("/api/assistant/chatgpt/sign-in", json={}))
    )
    thread.start()
    assert waiting.wait(5)
    assert client.post("/api/assistant/chatgpt/cancel", json={}).json() == {"cancelled": True}
    thread.join(10)
    (answer,) = answers
    assert answer.status_code == 409
    assert client.get("/api/assistant").json()["connected"] is False
    assert client.post("/api/assistant/chatgpt/cancel", json={}).json() == {"cancelled": False}


def test_an_unusable_credential_store_is_said(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> MemoryTokenStore:
        raise LLMError("no keychain backend is usable on this computer")

    monkeypatch.setattr(credentials, "default_store", broken)
    client = _app(project)
    assert "keychain" in client.get("/api/assistant").json()["storeProblem"]
    saved = client.post("/api/assistant/key", json={"provider": "openai", "key": "sk-oooooooo"})
    assert saved.status_code == 503
    assert "sk-oooo" not in saved.text


def test_a_saved_key_is_verified_only_once_it_has_answered(project: Path) -> None:
    from swatplus_studio.llm.backends.mock import MockBackend

    client = TestClient(server.create_app(project, backend=MockBackend()))
    assert client.get("/api/assistant").json()["verified"] is False
    assert _ask(client).status_code == 200
    assert client.get("/api/assistant").json()["verified"] is True
