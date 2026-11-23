"""Provider credentials: provider ids, key names, the token store, backends.

The ``config`` sub-app (writes keys) and ``check`` (reads keys to build a
backend) share everything in here, so the provider list, the keychain
naming scheme and the default store live in exactly one place.

* :data:`PROVIDERS`: providers that take an API key. :data:`PROVIDER_CHOICES`
  adds the offline ``mock`` backend for ``--provider``.
* :func:`key_name`: the token-store key for a provider (``<provider>_api_key``
  inside the ``swatplus-ai`` keyring service).
* :func:`default_store`: the production token store. Callers go through
  this module attribute (``credentials.default_store()``), never a copied
  reference, so tests swap the store with a single monkeypatch of
  ``swatplus_ai.llm.credentials.default_store``.
* :func:`build_backend`: the real backend for a provider and its key.
* :func:`stored_backend`: the backend of the first provider with a stored
  key, or None (the desktop app, which has no mock fallback).
* :data:`DEFAULT_MODELS`: each backend's built-in model, for help texts.
"""

from __future__ import annotations

from swatplus_ai.llm.backends.api_key import AnthropicBackend, OpenAIBackend
from swatplus_ai.llm.backends.mock import MockBackend
from swatplus_ai.llm.interface import LLMBackend, LLMError
from swatplus_ai.llm.tokens import KeyringTokenStore, TokenStore

PROVIDERS: tuple[str, ...] = ("anthropic", "openai")
MOCK_PROVIDER = "mock"
PROVIDER_CHOICES: tuple[str, ...] = (*PROVIDERS, MOCK_PROVIDER)

DEFAULT_MODELS: dict[str, str] = {
    "anthropic": AnthropicBackend.DEFAULT_MODEL,
    "openai": OpenAIBackend.DEFAULT_MODEL,
    MOCK_PROVIDER: MockBackend.DEFAULT_MODEL,
}


def key_name(provider: str) -> str:
    """Token-store key holding ``provider``'s API key."""
    return f"{provider}_api_key"


def default_store() -> TokenStore:
    """Build the production token store (the OS keychain).

    A function rather than an import-time singleton so tests can patch
    it to a :class:`~swatplus_ai.llm.tokens.MemoryTokenStore` without
    importing ``keyring``. Raises :class:`LLMError` when the optional
    ``keyring`` package is missing or no keychain backend is usable.
    """
    return KeyringTokenStore()


def build_backend(provider: str, api_key: str) -> LLMBackend:
    """Return the real backend for ``provider``, authenticated with ``api_key``."""
    if provider == "anthropic":
        return AnthropicBackend(api_key=api_key)
    if provider == "openai":
        return OpenAIBackend(api_key=api_key)
    raise LLMError(f"unknown provider {provider!r}; expected one of {', '.join(PROVIDERS)}")


def stored_backend() -> LLMBackend | None:
    """The backend of the first provider (in :data:`PROVIDERS` order) with a stored key.

    A ChatGPT sign-in (:mod:`.backends.chatgpt`) comes first. None when no
    key is stored or the keychain cannot be used.
    """
    from swatplus_ai.llm.backends import chatgpt

    signed_in = chatgpt.stored_backend()
    if signed_in is not None:
        return signed_in
    try:
        store = default_store()
    except LLMError:
        return None
    for provider in PROVIDERS:
        try:
            key = store.get(key_name(provider))
        except LLMError:
            continue
        if key:
            return build_backend(provider, key)
    return None


__all__ = [
    "DEFAULT_MODELS",
    "MOCK_PROVIDER",
    "PROVIDERS",
    "PROVIDER_CHOICES",
    "build_backend",
    "default_store",
    "key_name",
    "stored_backend",
]
