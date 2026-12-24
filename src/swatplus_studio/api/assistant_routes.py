"""The routes of the AI the user chooses (``/api/assistant/*``): keys, the choice, ChatGPT.

Authentication of the AI only; the questions themselves are answered by the
open project's app (``POST /api/assistant``, ``/api/setup-check/explain``).
See :mod:`swatplus_studio.llm.credentials` for the policy: the AI answers with
the provider the user chose, and turns off rather than switching.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import weakref
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Final, Literal

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from swatplus_studio.api.common import (
    Llm,
    ProjectSource,
    SignIn,
    json_only,
)
from swatplus_studio.api.models import (
    AssistantInfoVM,
)
from swatplus_studio.llm import credentials
from swatplus_studio.llm.backends import chatgpt
from swatplus_studio.llm.interface import LLMBackend, LLMError

if TYPE_CHECKING:
    from swatplus_studio.api.server import _OpenProject

_LOG = logging.getLogger(__name__)


class _AssistantKeyRequest(BaseModel):
    """Body of ``POST /api/assistant/key``: a provider and its API key (null removes it)."""

    model_config = ConfigDict(extra="ignore")

    provider: Literal["anthropic", "openai"]
    key: str | None = Field(default=None, min_length=8, max_length=500)


class _AssistantChoiceRequest(BaseModel):
    """Body of ``POST /api/assistant/provider``: the saved credential to answer with, or off."""

    model_config = ConfigDict(extra="ignore")

    provider: Literal["chatgpt", "anthropic", "openai", "off"]


class _SignInRequest(BaseModel):
    """Body of ``POST /api/assistant/chatgpt/sign-in``: register another account, or not."""

    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)

    new_account: bool = False


# The backends that answered a question in this process: a saved key is
# only known to work once it has, and no paid call is made to find out.
ANSWERED: weakref.WeakSet[Any] = weakref.WeakSet()

_USES: Final[dict[str, str]] = {
    "chatgpt": "plan",
    "anthropic": "api_key",
    "openai": "api_key",
    "mock": "offline",
}


def assistant_info_response(
    backend: LLMBackend | None, model: str | None, extra: Mapping[str, Any] | None = None
) -> JSONResponse:
    """Which AI answers, how it is paid, what is saved and what was chosen (no secret)."""
    provider = None if backend is None else provider_name(backend)
    saved = credentials.saved_credentials()
    account = chatgpt.SessionStore().last_account()
    info = AssistantInfoVM(
        connected=backend is not None,
        provider=provider,
        # a ChatGPT sign-in answers with the model picked for its account
        model=model or getattr(backend, "model", None),
        use=None if provider is None else _USES.get(provider),
        saved=list(saved.providers),
        choice=credentials.read_choice(),
        store_problem=saved.problem,
        chatgpt_account=None if account is None else (account.email or "ChatGPT account"),
        verified=backend is not None and backend in ANSWERED,
    )
    return JSONResponse(content={**info.model_dump(by_alias=True), **(extra or {})})


def provider_name(backend: LLMBackend) -> str:
    """``anthropic`` / ``openai`` / ``mock`` from the backend class name."""
    return type(backend).__name__.removesuffix("Backend").lower()


def register_assistant_routes(
    app: FastAPI,
    *,
    current: _OpenProject,
    llm: Llm,
    signing: SignIn,
    project_app: Callable[..., FastAPI],
) -> None:
    """Add the AI's routes to the server's ``app``; ``project_app`` builds a project app again."""

    @app.get("/api/assistant")
    def _assistant_info() -> JSONResponse:
        return assistant_info_response(llm.backend, llm.model)

    @app.post("/api/assistant/key")
    async def _set_assistant_key(request: Request) -> JSONResponse:
        """Keep a provider's API key and answer with it from now on; a null key removes it.

        Removing the key in use turns the AI off (another saved credential
        is never picked in its place); removing another leaves the AI as it is.
        """
        refused = json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _AssistantKeyRequest.model_validate(await request.json())
        except ValueError:
            # Not str(exc): pydantic's message repeats the input, the key.
            detail = "give the provider (anthropic or openai) and a key of 8 to 500 characters"
            return JSONResponse(status_code=422, content={"detail": detail})
        name = credentials.key_name(ask.provider)
        try:
            store = credentials.default_store()
            if ask.key is None:
                await asyncio.to_thread(store.delete, name)
            else:
                await asyncio.to_thread(store.set, name, ask.key)
        except LLMError as exc:
            detail = f"cannot keep the key in this computer's credential store: {exc}"
            return JSONResponse(status_code=503, content={"detail": detail})
        if ask.key is not None:
            credentials.choose(ask.provider)
            return await _answer_with(credentials.build_backend(ask.provider, ask.key))
        if credentials.read_choice() == ask.provider:
            credentials.choose(credentials.OFF)
            return await _answer_with(None)
        return assistant_info_response(llm.backend, llm.model)

    @app.post("/api/assistant/provider")
    async def _choose_assistant(request: Request) -> JSONResponse:
        """Answer with a credential already saved (no key typed again), or turn the AI off."""
        refused = json_only(request)
        if refused is not None:
            return refused
        try:
            ask = _AssistantChoiceRequest.model_validate(await request.json())
        except ValueError:
            detail = "give the provider: chatgpt, anthropic, openai or off"
            return JSONResponse(status_code=422, content={"detail": detail})
        if ask.provider == credentials.OFF:
            credentials.choose(credentials.OFF)
            return await _answer_with(None)
        backend = await asyncio.to_thread(credentials.backend_for, ask.provider)
        if backend is None:
            what = "ChatGPT sign-in" if ask.provider == credentials.CHATGPT else "key"
            detail = f"no {ask.provider} {what} is saved on this computer"
            return JSONResponse(status_code=409, content={"detail": detail})
        credentials.choose(ask.provider)
        return await _answer_with(backend)

    # The AI on a ChatGPT plan, through Sign in with ChatGPT
    # (llm/backends/chatgpt.py). The sign-in waits for the browser.
    async def _answer_with(
        backend: LLMBackend | None, extra: Mapping[str, Any] | None = None
    ) -> JSONResponse:
        llm.backend = backend
        llm.model = None  # the model picked for the account, or the provider's default
        started = current.app
        if started is not None:
            source: ProjectSource = started.state.source
            rebuilt = await asyncio.to_thread(
                project_app,
                source.path,
                observed=source.observed,
                backend=llm.backend,
                model=llm.model,
                calibration=source.calibration,
                reuse=started,
            )
            if current.app is started:
                current.app = rebuilt
        return assistant_info_response(llm.backend, llm.model, extra)

    @app.post("/api/assistant/chatgpt/sign-in")
    async def _chatgpt_sign_in(request: Request) -> JSONResponse:
        """Sign in with ChatGPT in the browser and answer with its plan from now on.

        The account signed in last is reauthorized with its client;
        ``{"newAccount": true}`` registers another. ``POST
        /api/assistant/chatgpt/cancel`` stops the wait (HTTP 409 here).
        """
        refused = json_only(request)
        if refused is not None:
            return refused
        try:
            body = await request.body()
            ask = _SignInRequest.model_validate(json.loads(body) if body.strip() else {})
        except ValueError:
            return JSONResponse(
                status_code=422, content={"detail": "give newAccount: true or false"}
            )
        store = chatgpt.SessionStore()
        cancel = threading.Event()
        signing.cancel = cancel
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                session = await chatgpt.sign_in(
                    store, client=client, new_account=ask.new_account, cancel=cancel
                )
        except chatgpt.SignInCancelled as exc:
            return JSONResponse(status_code=409, content={"detail": str(exc)})
        except LLMError as exc:
            return JSONResponse(status_code=502, content={"detail": str(exc)})
        finally:
            if signing.cancel is cancel:
                signing.cancel = None
        credentials.choose(credentials.CHATGPT)
        return await _answer_with(chatgpt.ChatGPTBackend(store, session))

    @app.post("/api/assistant/chatgpt/cancel")
    def _chatgpt_cancel(request: Request) -> JSONResponse:
        """Stop a sign-in that waits for the browser; it then saves nothing."""
        refused = json_only(request)
        if refused is not None:
            return refused
        waiting = signing.cancel
        if waiting is not None:
            waiting.set()
        return JSONResponse(content={"cancelled": waiting is not None})

    @app.post("/api/assistant/chatgpt/sign-out")
    async def _chatgpt_sign_out(request: Request) -> JSONResponse:
        """Sign out of ChatGPT and turn the AI off; no other saved credential answers instead.

        New questions stop first, then the session is revoked at OpenAI
        (tried again on a network failure) and its tokens are cleared. The
        answer says whether OpenAI confirmed the revocation (``signOut``).
        """
        refused = json_only(request)
        if refused is not None:
            return refused
        credentials.choose(credentials.OFF)
        await _answer_with(None)
        async with httpx.AsyncClient(timeout=30.0) as client:
            revoked = await chatgpt.sign_out(chatgpt.SessionStore(), client=client)
        if not revoked:
            _LOG.warning("OpenAI did not confirm the ChatGPT sign-out; disconnect in ChatGPT")
        return assistant_info_response(llm.backend, llm.model, {"signOut": {"revoked": revoked}})
