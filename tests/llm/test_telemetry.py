"""Tests for ``llm_call`` emission across every backend entrypoint.

The instrumentation lives in two files — ``api_key.py`` (Anthropic +
OpenAI, shared via ``_BaseBackend``) and ``mock.py``. Happy path, error
path (provider 401 / 429), and the disabled state are all covered for
``complete()``. ``stream()`` — wired in slice 7.2 — has its own trio of
tests that assert ``streaming=True``, that the *final* ``output_tokens``
wins over any earlier provisional count (Anthropic ``message_delta``),
and that a transport failure still fires ``llm_call`` with
``finish_reason="error"``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

import swatplus_ai.telemetry as telemetry
from swatplus_ai.llm.backends.api_key import AnthropicBackend, OpenAIBackend
from swatplus_ai.llm.backends.mock import MockBackend
from swatplus_ai.llm.interface import AuthError, Message, RateLimitError
from swatplus_ai.telemetry.sinks import InMemorySink

_MESSAGES = [
    Message(role="system", content="be terse"),
    Message(role="user", content="hi"),
]


# Telemetry state reset and the ``enable_telemetry`` fixture come from
# the root ``tests/conftest.py``.


# The real defaults on purpose: the Anthropic id (``claude-haiku-4-5-20251001``)
# is long and dated, which is exactly the shape the redactor's token
# heuristic used to erase. ``model`` is an identifier field, so it must
# round-trip through telemetry intact.
_ANTHROPIC_MODEL = AnthropicBackend.DEFAULT_MODEL
_OPENAI_MODEL = OpenAIBackend.DEFAULT_MODEL


def _anthropic_ok(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "msg_01",
            "type": "message",
            "role": "assistant",
            "model": _ANTHROPIC_MODEL,
            "content": [{"type": "text", "text": "hello"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 4, "output_tokens": 1},
        },
    )


def _openai_ok(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "model": _OPENAI_MODEL,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "hello"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        },
    )


def _only(events: list[Any], event_type: str) -> list[Any]:
    return [e for e in events if e.event_type == event_type]


async def test_anthropic_complete_emits_llm_call(enable_telemetry: None) -> None:
    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(_anthropic_ok))
    try:
        backend = AnthropicBackend(api_key="sk-test", client=client)
        await backend.complete(_MESSAGES, model=_ANTHROPIC_MODEL)
    finally:
        await client.aclose()

    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["provider"] == "anthropic"
    assert fields["model"] == _ANTHROPIC_MODEL
    assert fields["input_tokens"] == 4
    assert fields["output_tokens"] == 1
    assert fields["finish_reason"] == "stop"
    assert fields["streaming"] is False
    # perf_counter is monotonic but for a mock-transport round-trip
    # ``0 ms`` is a legitimate outcome; just require non-negative.
    assert isinstance(fields["duration_ms"], int)
    assert fields["duration_ms"] >= 0


async def test_openai_complete_emits_llm_call(enable_telemetry: None) -> None:
    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(_openai_ok))
    try:
        backend = OpenAIBackend(api_key="sk-test", client=client)
        await backend.complete(_MESSAGES)
    finally:
        await client.aclose()

    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["provider"] == "openai"
    assert fields["model"] == _OPENAI_MODEL
    assert fields["input_tokens"] == 7
    assert fields["output_tokens"] == 3
    assert fields["finish_reason"] == "stop"
    assert fields["streaming"] is False


async def test_mock_complete_emits_llm_call(enable_telemetry: None) -> None:
    sink = InMemorySink()
    telemetry.configure(sink)
    backend = MockBackend(replies=["hi there"])
    await backend.complete(_MESSAGES)

    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["provider"] == "mock"
    assert fields["model"] == "mock-model"
    # Mock accounts by character length; both sides are positive.
    assert fields["input_tokens"] > 0
    assert fields["output_tokens"] == len("hi there")
    assert fields["finish_reason"] == "stop"
    assert fields["streaming"] is False


async def test_complete_with_telemetry_disabled_emits_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Env-var override short-circuits before any Event is built.
    monkeypatch.setenv("SWATPLUS_AI_NO_LOG", "1")
    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(_anthropic_ok))
    try:
        backend = AnthropicBackend(api_key="sk-test", client=client)
        await backend.complete(_MESSAGES)
    finally:
        await client.aclose()
    assert sink.events == []


async def test_auth_error_emits_llm_call_with_finish_reason_error(
    enable_telemetry: None,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid key"}})

    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        backend = AnthropicBackend(api_key="sk-bad", client=client)
        with pytest.raises(AuthError):
            await backend.complete(_MESSAGES, model=_ANTHROPIC_MODEL)
    finally:
        await client.aclose()

    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["finish_reason"] == "error"
    assert fields["exception"] == "AuthError"
    # Error path: ``model`` is the resolved target (the one we tried
    # to call), not a response model — the response never arrived.
    assert fields["model"] == _ANTHROPIC_MODEL
    assert fields["input_tokens"] == 0
    assert fields["output_tokens"] == 0


async def test_rate_limit_error_emits_llm_call_with_finish_reason_error(
    enable_telemetry: None,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "slow down"}})

    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        backend = OpenAIBackend(api_key="sk-test", client=client)
        with pytest.raises(RateLimitError):
            await backend.complete(_MESSAGES)
    finally:
        await client.aclose()

    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["finish_reason"] == "error"
    assert fields["exception"] == "RateLimitError"
    assert fields["provider"] == "openai"


async def test_contract_identity_across_telemetry_toggle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Same call, once with telemetry disabled and once with it on and
    # an attached sink — the LLMResponse bytes must be identical.
    client_a = httpx.AsyncClient(transport=httpx.MockTransport(_openai_ok))
    client_b = httpx.AsyncClient(transport=httpx.MockTransport(_openai_ok))
    try:
        monkeypatch.setenv("SWATPLUS_AI_NO_LOG", "1")
        backend_off = OpenAIBackend(api_key="sk-test", client=client_a)
        baseline = await backend_off.complete(_MESSAGES)

        monkeypatch.delenv("SWATPLUS_AI_NO_LOG", raising=False)

        def _on(*_a: Any, **_k: Any) -> bool:
            return True

        monkeypatch.setattr("swatplus_ai.telemetry.config.is_enabled", _on)
        telemetry.configure(InMemorySink())
        backend_on = OpenAIBackend(api_key="sk-test", client=client_b)
        instrumented = await backend_on.complete(_MESSAGES)
    finally:
        await client_a.aclose()
        await client_b.aclose()

    # Pydantic LLMResponse is frozen → structural equality is the contract.
    assert baseline == instrumented


async def test_stream_emits_llm_call_anthropic(enable_telemetry: None) -> None:
    # Anthropic SSE: message_start carries input_tokens + initial output_tokens,
    # content_block_delta carries the text, message_delta carries the *final*
    # output_tokens + stop_reason, message_stop terminates. The accounting
    # dict in ``stream()`` must merge all three metadata frames — the final
    # output_tokens value we assert here comes from the message_delta, not
    # the message_start.
    def sse_handler(_request: httpx.Request) -> httpx.Response:
        frames = [
            ("message_start", {"message": {"usage": {"input_tokens": 5, "output_tokens": 1}}}),
            ("content_block_start", {"index": 0}),
            ("content_block_delta", {"delta": {"type": "text_delta", "text": "he"}}),
            ("content_block_delta", {"delta": {"type": "text_delta", "text": "ll"}}),
            ("content_block_delta", {"delta": {"type": "text_delta", "text": "o"}}),
            ("content_block_stop", {"index": 0}),
            (
                "message_delta",
                {"delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 7}},
            ),
            ("message_stop", {}),
        ]
        body_parts: list[str] = []
        for event, data in frames:
            body_parts.append(f"event: {event}\ndata: {json.dumps(data)}\n\n")
        return httpx.Response(
            200,
            content="".join(body_parts).encode("utf-8"),
            headers={"content-type": "text/event-stream"},
        )

    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(sse_handler))
    try:
        backend = AnthropicBackend(api_key="sk-test", client=client)
        chunks = [chunk async for chunk in backend.stream(_MESSAGES, model=_ANTHROPIC_MODEL)]
    finally:
        await client.aclose()

    assert "".join(chunks) == "hello"
    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["provider"] == "anthropic"
    assert fields["model"] == _ANTHROPIC_MODEL
    assert fields["streaming"] is True
    assert fields["input_tokens"] == 5
    # message_delta's output_tokens must win over message_start's — final, not initial.
    assert fields["output_tokens"] == 7
    assert fields["finish_reason"] == "stop"
    assert isinstance(fields["duration_ms"], int)
    assert fields["duration_ms"] >= 0


async def test_stream_emits_llm_call_openai(enable_telemetry: None) -> None:
    # OpenAI SSE with stream_options.include_usage=true: content chunks carry
    # delta.content, the penultimate chunk carries finish_reason, the *final*
    # frame carries usage and an empty choices list, then [DONE].
    def sse_handler(_request: httpx.Request) -> httpx.Response:
        body = (
            "data: "
            + json.dumps(
                {"choices": [{"index": 0, "delta": {"content": "hi "}, "finish_reason": None}]}
            )
            + "\n\n"
            "data: "
            + json.dumps(
                {"choices": [{"index": 0, "delta": {"content": "there"}, "finish_reason": None}]}
            )
            + "\n\n"
            "data: "
            + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
            + "\n\n"
            "data: "
            + json.dumps({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 4}})
            + "\n\n"
            "data: [DONE]\n\n"
        )
        return httpx.Response(
            200,
            content=body.encode("utf-8"),
            headers={"content-type": "text/event-stream"},
        )

    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(sse_handler))
    try:
        backend = OpenAIBackend(api_key="sk-test", client=client)
        chunks = [chunk async for chunk in backend.stream(_MESSAGES, model=_OPENAI_MODEL)]
    finally:
        await client.aclose()

    assert "".join(chunks) == "hi there"
    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["provider"] == "openai"
    assert fields["model"] == _OPENAI_MODEL
    assert fields["streaming"] is True
    assert fields["input_tokens"] == 9
    assert fields["output_tokens"] == 4
    assert fields["finish_reason"] == "stop"


async def test_stream_emits_llm_call_on_error(enable_telemetry: None) -> None:
    # Transport blows up mid-stream (pre-response). Instrumentation must
    # still fire with finish_reason="error" and exception=<type name>,
    # so observability doesn't have a silent hole on transport failure.
    def sse_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid key"}})

    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(sse_handler))
    try:
        backend = OpenAIBackend(api_key="sk-bad", client=client)
        with pytest.raises(AuthError):
            async for _ in backend.stream(_MESSAGES, model=_OPENAI_MODEL):
                pass
    finally:
        await client.aclose()

    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["provider"] == "openai"
    assert fields["model"] == _OPENAI_MODEL
    assert fields["streaming"] is True
    assert fields["finish_reason"] == "error"
    assert fields["exception"] == "AuthError"


async def test_mock_complete_reports_model_override(enable_telemetry: None) -> None:
    # The ``model`` arg on ``complete()`` flows into both the response
    # and the emitted event — important because MockBackend is the
    # primary fixture for downstream module tests.
    sink = InMemorySink()
    telemetry.configure(sink)
    backend = MockBackend()
    await backend.complete(_MESSAGES, model="custom-mock-2")

    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    assert events[0].fields["model"] == "custom-mock-2"


class _StallsAfterFrames(httpx.AsyncByteStream):
    """SSE body that delivers ``frames`` and then never completes.

    Models a proxy that keeps the connection open after the last event:
    the next read times out. ``closed`` records whether the client
    released the response.
    """

    def __init__(self, frames: list[bytes]) -> None:
        self._frames = frames
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for frame in self._frames:
            yield frame
        raise httpx.ReadTimeout("proxy held the connection open")

    async def aclose(self) -> None:
        self.closed = True


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


async def test_anthropic_stream_ends_at_message_stop_without_waiting(
    enable_telemetry: None,
) -> None:
    # Before: the stream ignored ``message_stop`` and kept reading, so a
    # proxy that stalls afterwards turned a finished answer into a
    # ReadTimeout. The final usage is already on ``message_delta``.
    body = _StallsAfterFrames(
        [
            _sse("message_start", {"message": {"usage": {"input_tokens": 5, "output_tokens": 1}}}),
            _sse("content_block_delta", {"delta": {"type": "text_delta", "text": "done"}}),
            _sse(
                "message_delta",
                {"delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}},
            ),
            _sse("message_stop", {}),
        ]
    )

    def sse_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=body)

    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(sse_handler))
    try:
        backend = AnthropicBackend(api_key="sk-test", client=client)
        chunks = [chunk async for chunk in backend.stream(_MESSAGES, model=_ANTHROPIC_MODEL)]
    finally:
        await client.aclose()

    assert "".join(chunks) == "done"
    # The response was released as soon as the message ended.
    assert body.closed
    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["finish_reason"] == "stop"
    assert fields["input_tokens"] == 5
    assert fields["output_tokens"] == 3
    assert "exception" not in fields


async def test_openai_stream_still_reads_past_finish_reason_for_usage(
    enable_telemetry: None,
) -> None:
    # OpenAI's usage frame trails the finish_reason chunk, so the stream
    # must not stop at ``finish_reason``; a stall *after* [DONE] is never
    # reached because ``[DONE]`` ends the read.
    body = _StallsAfterFrames(
        [
            b'data: {"choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": null}]}\n\n',
            b'data: {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}\n\n',
            b'data: {"choices": [], "usage": {"prompt_tokens": 2, "completion_tokens": 1}}\n\n',
            b"data: [DONE]\n\n",
        ]
    )

    def sse_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=body)

    sink = InMemorySink()
    telemetry.configure(sink)
    client = httpx.AsyncClient(transport=httpx.MockTransport(sse_handler))
    try:
        backend = OpenAIBackend(api_key="sk-test", client=client)
        chunks = [chunk async for chunk in backend.stream(_MESSAGES, model=_OPENAI_MODEL)]
    finally:
        await client.aclose()

    assert "".join(chunks) == "ok"
    fields = _only(sink.events, "llm_call")[0].fields
    assert fields["input_tokens"] == 2
    assert fields["output_tokens"] == 1
    assert fields["finish_reason"] == "stop"


async def test_mock_stream_emits_llm_call(enable_telemetry: None) -> None:
    sink = InMemorySink()
    telemetry.configure(sink)
    backend = MockBackend(replies=["streamed reply"], chunk_size=4)
    chunks = [chunk async for chunk in backend.stream(_MESSAGES, model="mock-stream")]

    assert "".join(chunks) == "streamed reply"
    events = _only(sink.events, "llm_call")
    assert len(events) == 1
    fields = events[0].fields
    assert fields["provider"] == "mock"
    assert fields["model"] == "mock-stream"
    assert fields["streaming"] is True
    assert fields["input_tokens"] == sum(len(m.content) for m in _MESSAGES)
    assert fields["output_tokens"] == len("streamed reply")
    assert fields["finish_reason"] == "stop"


async def test_mock_stream_abandoned_early_emits_nothing(enable_telemetry: None) -> None:
    # Same rule as the real backends: a consumer-side abort is not a call
    # outcome, so no ``llm_call`` is recorded.
    sink = InMemorySink()
    telemetry.configure(sink)
    stream = MockBackend(replies=["a long reply"], chunk_size=2).stream(_MESSAGES)
    async for _chunk in stream:
        break
    await stream.aclose()  # type: ignore[attr-defined]
    assert _only(sink.events, "llm_call") == []
