"""LLM gateway — provider-agnostic interface for prompt completion & streaming."""

from __future__ import annotations

from swatplus_studio.llm.backends.api_key import AnthropicBackend, OpenAIBackend
from swatplus_studio.llm.backends.mock import MockBackend
from swatplus_studio.llm.interface import (
    AuthError,
    LLMBackend,
    LLMError,
    LLMResponse,
    Message,
    RateLimitError,
    Role,
    split_system,
)
from swatplus_studio.llm.tokens import KeyringTokenStore, MemoryTokenStore, TokenStore

__all__ = [
    "AnthropicBackend",
    "AuthError",
    "KeyringTokenStore",
    "LLMBackend",
    "LLMError",
    "LLMResponse",
    "MemoryTokenStore",
    "Message",
    "MockBackend",
    "OpenAIBackend",
    "RateLimitError",
    "Role",
    "TokenStore",
    "split_system",
]
