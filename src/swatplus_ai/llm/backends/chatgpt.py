"""ChatGPT plan usage through OpenAI's Sign in with ChatGPT.

An open-source client registers itself on the first sign-in (the
``dynamic_agent_client`` client id), then answers through the Responses API
on the user's ChatGPT Plus or Pro plan instead of an API key. The flow and
its rules follow OpenAI's guide for open-source clients
(https://developers.openai.com/siwc/token-sharing-open-source):

* sign-in: Authorization Code with PKCE, ``state`` and ``nonce``, and a
  loopback redirect on 127.0.0.1 that listens before the browser opens;
* the client id issued on the callback is the one kept (never
  ``dynamic_agent_client``), and the granted scopes must include the plan
  scope before any request;
* tokens: a one-hour access token and a rotating 30-day refresh token,
  refreshed near expiry and saved together;
* requests: ``POST /v1/responses`` with ``store: false`` and
  ``stream: true``, no ``temperature`` or ``max_output_tokens``, and the
  system text as ``instructions`` (system-role items are refused).

The session (tokens and the model picked for the account) is one file in
the app's folder under the user's local app data, encrypted for the
Windows user with DPAPI: the tokens are longer than a Windows credential
can hold, so the credential store that keeps the API keys cannot take them.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import http.server
import json
import os
import secrets
import socket
import sys
import time
import urllib.parse
import uuid
import webbrowser
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, ClassVar, Final

import httpx

from swatplus_ai.llm.backends.api_key import _BaseBackend
from swatplus_ai.llm.interface import (
    AuthError,
    LLMError,
    LLMResponse,
    Message,
    RateLimitError,
    split_system,
)

AUTH_URL: Final = "https://auth.openai.com/api/accounts/authorize"
TOKEN_URL: Final = "https://auth.openai.com/api/accounts/oauth/token"
OIDC_CONFIG_URL: Final = "https://auth.openai.com/.well-known/openid-configuration"
ISSUER: Final = "https://auth.openai.com"
RESOURCE: Final = "https://api.openai.com/v1"
MODELS_URL: Final = "https://api.openai.com/v1/models"
RESPONSES_URL: Final = "https://api.openai.com/v1/responses"
REGISTRATION_CLIENT_ID: Final = "dynamic_agent_client"
PLAN_SCOPE: Final = "chatgpt.tokens.use.direct"
SCOPE: Final = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
APP_NAME: Final = "SWAT+ai"
CALLBACK_PATH: Final = "/auth/callback"
PREFERRED_PORT: Final = 1455
SIGN_IN_TIMEOUT_S: Final = 300.0
_REFRESH_MARGIN_S: Final = 120.0
_PLAN_LIMIT_CODES: Final = frozenset(
    {"subscription_sharing_usage_limit_exceeded", "subscription_sharing_usage_unavailable"}
)

_PAGE: Final = (
    "<!doctype html><html><head><meta charset='utf-8'><title>SWAT+ai</title></head>"
    "<body style='font-family:sans-serif;margin:48px'><h2>SWAT+ai</h2><p>{text}</p></body></html>"
)


@dataclasses.dataclass(frozen=True)
class ChatGPTSession:
    """One signed-in ChatGPT account: its issued client id, tokens and model."""

    client_id: str
    access_token: str
    refresh_token: str
    id_token: str
    expires_at: float
    scope: str
    subject: str
    email: str | None
    model: str
    saved_at: float


# ----- local storage ------------------------------------------------------------


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _CRYPTPROTECT_UI_FORBIDDEN: Final = 0x1

    def _dpapi(data: bytes, *, protect: bool) -> bytes:
        buffer = ctypes.create_string_buffer(data, len(data))
        blob_in = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DataBlob()
        crypt32 = ctypes.windll.crypt32
        call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        flags = _CRYPTPROTECT_UI_FORBIDDEN
        if not call(ctypes.byref(blob_in), None, None, None, None, flags, ctypes.byref(blob_out)):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)

    def _protect(data: bytes) -> bytes:
        return _dpapi(data, protect=True)

    def _unprotect(data: bytes) -> bytes:
        return _dpapi(data, protect=False)

else:  # the file is only readable by its owner (chmod 600 below)

    def _protect(data: bytes) -> bytes:
        return data

    def _unprotect(data: bytes) -> bytes:
        return data


def app_data_dir() -> Path:
    """The desktop app's own folder (the Windows launcher keeps its log there too)."""
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SWATplus-ai"


class SessionStore:
    """The saved ChatGPT session and this computer's host id, in the app's folder."""

    def __init__(
        self,
        folder: Path | None = None,
        *,
        protect: Callable[[bytes], bytes] = _protect,
        unprotect: Callable[[bytes], bytes] = _unprotect,
    ) -> None:
        self._folder = folder or app_data_dir()
        self._protect = protect
        self._unprotect = unprotect

    @property
    def session_file(self) -> Path:
        return self._folder / "chatgpt_session.bin"

    def host_id(self) -> str:
        """This computer's ``ext_agent_host_id``: made once, then reused for every sign-in.

        OpenAI takes ``urn:uuid:`` and the hyphenated form of a UUIDv4 made
        once per host. A bare hex UUID (kept by the first version of this
        option, which OpenAI refused) is rewritten in that form.
        """
        path = self._folder / "chatgpt_host_id.txt"
        try:
            kept = path.read_text(encoding="utf-8").strip()
        except OSError:
            kept = ""
        if kept.startswith("urn:uuid:"):
            return kept
        try:
            made = f"urn:uuid:{uuid.UUID(hex=kept)}"
        except ValueError:
            made = f"urn:uuid:{uuid.uuid4()}"
        self._folder.mkdir(parents=True, exist_ok=True)
        path.write_text(made, encoding="utf-8")
        return made

    def load(self) -> ChatGPTSession | None:
        """The saved session, or None (none saved, or it cannot be read back)."""
        try:
            raw = json.loads(self._unprotect(self.session_file.read_bytes()).decode("utf-8"))
            return ChatGPTSession(**raw)
        except (OSError, ValueError, TypeError):
            return None

    def save(self, session: ChatGPTSession) -> None:
        """Replace the saved session in one step (written aside, then renamed)."""
        self._folder.mkdir(parents=True, exist_ok=True)
        data = self._protect(json.dumps(dataclasses.asdict(session)).encode("utf-8"))
        partial = self.session_file.with_suffix(".tmp")
        partial.write_bytes(data)
        if sys.platform != "win32":
            partial.chmod(0o600)
        os.replace(partial, self.session_file)

    def clear(self) -> None:
        self.session_file.unlink(missing_ok=True)


# ----- sign-in ------------------------------------------------------------------


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def code_challenge(verifier: str) -> str:
    """The S256 PKCE challenge of ``verifier`` (RFC 7636, 4.2)."""
    return _b64url(hashlib.sha256(verifier.encode("ascii")).digest())


def authorize_url(
    *, host_id: str, redirect_uri: str, state: str, nonce: str, challenge: str
) -> str:
    """The first-registration authorize URL; every value URL-encoded (spaces as %20)."""
    params = {
        "client_id": REGISTRATION_CLIENT_ID,
        "agent_name_hint": APP_NAME,
        "ext_agent_host_id": host_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": SCOPE,
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params, quote_via=urllib.parse.quote)}"


class _LoopbackServer(http.server.HTTPServer):
    """An HTTP server that owns its port alone.

    ``HTTPServer`` sets ``SO_REUSEADDR``, which on Windows lets another
    process bind the same port and receive the sign-in redirect; the port
    is taken exclusively instead.
    """

    allow_reuse_address = False

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _Callback:
    """A one-shot listener for the sign-in redirect, bound before the browser opens.

    It takes port 1455, as OpenAI's guide shows, or any free port when that
    one is busy (only the port of the redirect may change). A request
    without this attempt's ``state`` (a web page or another program calling
    the port) is answered 400 and ignored, so it cannot end the sign-in.
    """

    def __init__(self, state: str) -> None:
        captured: dict[str, str] = {}
        self.params = captured

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != CALLBACK_PATH:
                    self.send_error(404)
                    return
                query = dict(urllib.parse.parse_qsl(parsed.query))
                if query.get("state") != state:
                    self.send_error(400, "not the answer to this sign-in")
                    return
                captured.update(query)
                text = (
                    "Signed in. You can close this tab and go back to SWAT+ai."
                    if "code" in captured
                    else "The sign-in was not completed. You can close this tab."
                )
                body = _PAGE.format(text=text).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        try:
            self._server: http.server.HTTPServer = _LoopbackServer(
                ("127.0.0.1", PREFERRED_PORT), Handler
            )
        except OSError:
            self._server = _LoopbackServer(("127.0.0.1", 0), Handler)
        self.redirect_uri = f"http://127.0.0.1:{self._server.server_port}{CALLBACK_PATH}"

    def wait(self, timeout: float) -> dict[str, str]:
        """The redirect's query parameters; AuthError when none comes within ``timeout``."""
        self._server.timeout = 0.5
        deadline = time.monotonic() + timeout
        try:
            while not self.params:
                if time.monotonic() > deadline:
                    raise AuthError("the ChatGPT sign-in was not finished in the browser in time")
                self._server.handle_request()
        finally:
            self._server.server_close()
        return dict(self.params)


async def sign_in(
    store: SessionStore,
    *,
    client: httpx.AsyncClient,
    open_browser: Callable[[str], object] = webbrowser.open,
    timeout: float = SIGN_IN_TIMEOUT_S,
) -> ChatGPTSession:
    """Sign in with ChatGPT in the system browser, save the session and return it."""
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    callback = _Callback(state)
    open_browser(
        authorize_url(
            host_id=store.host_id(),
            redirect_uri=callback.redirect_uri,
            state=state,
            nonce=nonce,
            challenge=code_challenge(verifier),
        )
    )
    params = await asyncio.to_thread(callback.wait, timeout)
    if params.get("state") != state:
        raise AuthError("the ChatGPT sign-in answer does not belong to this request; try again")
    if "error" in params:
        detail = params.get("error_description") or params["error"]
        raise AuthError(f"the ChatGPT sign-in was not completed: {detail}")
    code = params.get("code")
    issued = params.get("client_id")
    if not code:
        raise AuthError("the ChatGPT sign-in returned no authorization code")
    if not issued or issued == REGISTRATION_CLIENT_ID:
        raise AuthError("OpenAI did not register SWAT+ai as a client (no client id came back)")
    tokens = await _token_request(
        client,
        {
            "grant_type": "authorization_code",
            "client_id": issued,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": callback.redirect_uri,
            "resource": RESOURCE,
        },
    )
    id_token = _required(tokens, "id_token")
    claims = _id_token_claims(id_token, client_id=issued, nonce=nonce)
    scope = str(tokens.get("scope") or params.get("scope") or "")
    if PLAN_SCOPE not in scope.split():
        raise AuthError(
            "this ChatGPT account did not allow its plan to be used here (a Plus or Pro plan is needed)"
        )
    access = _required(tokens, "access_token")
    session = ChatGPTSession(
        client_id=issued,
        access_token=access,
        refresh_token=_required(tokens, "refresh_token"),
        id_token=id_token,
        expires_at=time.time() + float(tokens.get("expires_in", 3600)),
        scope=scope,
        subject=str(claims["sub"]),
        email=None if claims.get("email") is None else str(claims["email"]),
        model="",
        saved_at=time.time(),
    )
    # Kept before the model is looked up: a catalog problem must not lose the
    # sign-in (and the client OpenAI just registered); the backend looks the
    # model up again on its first request.
    store.save(session)
    try:
        session = dataclasses.replace(session, model=await _plan_model(client, access))
    except LLMError:
        return session
    store.save(session)
    return session


def _id_token_claims(id_token: str, *, client_id: str, nonce: str) -> dict[str, Any]:
    """The ID token's claims, checked as OpenID Connect asks of a code-flow client.

    The token came straight from the token endpoint over TLS, so the TLS
    check of that server stands in for the signature check (OpenID Connect
    Core 1.0, section 3.1.3.7, item 6). Issuer, audience, expiry and nonce
    are checked here.
    """
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as exc:
        raise AuthError("the ChatGPT sign-in returned an unreadable ID token") from exc
    if not isinstance(claims, dict):
        raise AuthError("the ChatGPT sign-in returned an unreadable ID token")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    try:
        expired = float(claims.get("exp", 0)) <= time.time()
    except (TypeError, ValueError):
        expired = True
    if (
        str(claims.get("iss", "")).rstrip("/") != ISSUER
        or client_id not in audiences
        or claims.get("nonce") != nonce
        or expired
        or not claims.get("sub")
    ):
        raise AuthError("the ChatGPT sign-in returned an ID token for another request; try again")
    return claims


async def _token_request(client: httpx.AsyncClient, form: dict[str, str]) -> dict[str, Any]:
    try:
        response = await client.post(TOKEN_URL, data=form)
    except httpx.HTTPError as exc:
        raise LLMError(f"cannot reach OpenAI's sign-in service: {type(exc).__name__}") from exc
    if response.status_code >= 400:
        raise AuthError(
            f"OpenAI's sign-in service answered HTTP {response.status_code}: {response.text[:300]}"
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise AuthError("OpenAI's sign-in service answered with a body that is not JSON") from exc
    if not isinstance(body, dict):
        raise AuthError("OpenAI's sign-in service answered with a body that is not an object")
    return body


def _required(tokens: dict[str, Any], name: str) -> str:
    value = tokens.get(name)
    if not value:
        raise AuthError(f"OpenAI's sign-in service did not return {name}")
    return str(value)


async def _plan_model(client: httpx.AsyncClient, access_token: str) -> str:
    """The first model the account's catalog lists for display, in the server's order.

    The plan's catalog is ``{"models": [{"slug", "display_name",
    "visibility"}, ...]}``: the models to offer have ``visibility ==
    "list"``, and ``slug`` is the ``model`` of a Responses request.
    """
    try:
        response = await client.get(MODELS_URL, headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError as exc:
        raise LLMError(f"cannot read the ChatGPT model list: {type(exc).__name__}") from exc
    if response.status_code >= 400:
        raise AuthError(f"the ChatGPT model list answered HTTP {response.status_code}")
    try:
        body = response.json()
        models = body.get("models") or []
    except (ValueError, AttributeError) as exc:
        raise LLMError("the ChatGPT model list is not readable") from exc
    listed = [
        str(item["slug"])
        for item in models
        if isinstance(item, dict) and item.get("visibility") == "list" and item.get("slug")
    ]
    if not listed:
        seen = ", ".join(sorted(body)) if isinstance(body, dict) else type(body).__name__
        raise LLMError(
            f"this ChatGPT account lists no model it can use here (the list had: {seen})"
        )
    return listed[0]


async def refresh(
    store: SessionStore, session: ChatGPTSession, *, client: httpx.AsyncClient
) -> ChatGPTSession:
    """A renewed session (new access token, rotated refresh token), saved."""
    tokens = await _token_request(
        client,
        {
            "grant_type": "refresh_token",
            "client_id": session.client_id,
            "refresh_token": session.refresh_token,
            "resource": RESOURCE,
        },
    )
    renewed = dataclasses.replace(
        session,
        access_token=_required(tokens, "access_token"),
        refresh_token=str(tokens.get("refresh_token") or session.refresh_token),
        id_token=str(tokens.get("id_token") or session.id_token),
        expires_at=time.time() + float(tokens.get("expires_in", 3600)),
        scope=str(tokens.get("scope") or session.scope),
        saved_at=time.time(),
    )
    store.save(renewed)
    return renewed


async def sign_out(store: SessionStore, *, client: httpx.AsyncClient) -> bool:
    """Revoke the session at OpenAI and forget it here; whether OpenAI confirmed it."""
    session = store.load()
    if session is None:
        store.clear()
        return True
    confirmed = False
    try:
        config = (await client.get(OIDC_CONFIG_URL)).json()
        response = await client.post(
            str(config["revocation_endpoint"]),
            data={
                "token": session.refresh_token,
                "token_type_hint": "refresh_token",
                "client_id": session.client_id,
            },
        )
        confirmed = response.status_code == 200
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        confirmed = False
    store.clear()
    return confirmed


# ----- the backend --------------------------------------------------------------


class ChatGPTBackend(_BaseBackend):
    """The Responses API on the signed-in ChatGPT plan (see the module docstring)."""

    PROVIDER: ClassVar[str] = "chatgpt"
    # The usage rides on ``response.completed``, the end marker itself.
    STOP_ON_DONE: ClassVar[bool] = True

    def __init__(
        self,
        store: SessionStore,
        session: ChatGPTSession,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(client=client)
        self._store = store
        self._session = session
        self._renewing = asyncio.Lock()  # one refresh at a time: the refresh token rotates

    @property
    def model(self) -> str:
        return self._session.model

    async def _fresh(self) -> None:
        """Renew the access token near expiry, and find the model if the sign-in could not."""
        async with self._renewing:
            if self._session.expires_at - _REFRESH_MARGIN_S <= time.time():
                self._session = await refresh(self._store, self._session, client=self._client)
            if not self._session.model:
                model = await _plan_model(self._client, self._session.access_token)
                self._session = dataclasses.replace(self._session, model=model)
                self._store.save(self._session)

    def _endpoint(self) -> str:
        return RESPONSES_URL

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._session.access_token}",
            "content-type": "application/json",
        }

    def _build_body(
        self,
        messages: list[Message],
        model: str,
        max_tokens: int,
        temperature: float,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        # max_tokens and temperature are not taken on the plan route.
        system, rest = split_system(messages)
        body: dict[str, Any] = {
            "model": model,
            "input": [
                {"role": "developer" if m.role == "system" else m.role, "content": m.content}
                for m in rest
            ],
            "store": False,
            "stream": True,
        }
        if system is not None:
            body["instructions"] = system
        return body

    def _parse_sse_delta(self, frame: dict[str, Any]) -> tuple[str | None, bool]:
        data = frame.get("data", {}) or {}
        kind = frame.get("event") or data.get("type")
        if kind == "response.output_text.delta":
            delta = data.get("delta")
            return (str(delta) if delta else None, False)
        if kind in ("response.completed", "response.incomplete"):
            return (None, True)
        if kind in ("response.failed", "error"):
            raise _response_error(data)
        return (None, False)

    def _parse_sse_accounting(self, frame: dict[str, Any]) -> dict[str, Any] | None:
        data = frame.get("data", {}) or {}
        kind = frame.get("event") or data.get("type")
        if kind not in ("response.completed", "response.incomplete"):
            return None
        result: dict[str, Any] = {
            "finish_reason": "stop" if kind == "response.completed" else "length"
        }
        usage = (data.get("response") or {}).get("usage") or {}
        if "input_tokens" in usage:
            result["input_tokens"] = int(usage["input_tokens"])
        if "output_tokens" in usage:
            result["output_tokens"] = int(usage["output_tokens"])
        return result

    async def stream(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]:
        await self._fresh()
        async for delta in super().stream(
            messages,
            model=model or self._session.model,
            max_tokens=max_tokens,
            temperature=temperature,
        ):
            yield delta

    async def complete(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """The plan answers only as a stream: the whole stream, collected."""
        resolved = model or self._session.model
        text = "".join([delta async for delta in self.stream(messages, model=resolved)])
        return LLMResponse(
            text=text, model=resolved, input_tokens=0, output_tokens=0, finish_reason="stop"
        )


def _response_error(data: dict[str, Any]) -> LLMError:
    error = data.get("error") or (data.get("response") or {}).get("error") or {}
    code = str(error.get("code") or "") if isinstance(error, dict) else ""
    message = str(error.get("message") or "") if isinstance(error, dict) else str(error)
    if code in _PLAN_LIMIT_CODES:
        return RateLimitError(f"the ChatGPT plan's usage in apps is used up for now ({code})")
    return LLMError(f"ChatGPT answered with an error: {message or code or 'unknown error'}")


def stored_backend(store: SessionStore | None = None) -> ChatGPTBackend | None:
    """The backend of the saved ChatGPT session, or None when nobody is signed in."""
    kept = store or SessionStore()
    session = kept.load()
    return None if session is None else ChatGPTBackend(kept, session)


__all__ = [
    "ChatGPTBackend",
    "ChatGPTSession",
    "SessionStore",
    "authorize_url",
    "code_challenge",
    "refresh",
    "sign_in",
    "sign_out",
    "stored_backend",
]
