"""``swatplus-studio config`` sub-app: manage per-provider API keys.

Four sibling commands:

* ``config set-key <provider>``: store a key. The key is read from a
  hidden prompt (or from stdin when passed as ``-``) so it never lands
  in shell history; an explicit ``<key>`` argument still works for
  scripting.
* ``config show-key <provider>`` — report ``present`` / ``unset``
  without ever echoing the key or a prefix of it. That is a deliberate
  security floor, not an ergonomic regression: printing even the first
  few characters to a terminal ends up in screenshots and scrollback.
* ``config delete-key <provider>`` — idempotent remove.
* ``config status`` — two-line summary across both providers.

Backing store: :func:`swatplus_studio.llm.credentials.default_store` (the
OS keychain via :class:`~swatplus_studio.llm.tokens.KeyringTokenStore`),
patched to an in-memory store by the test suite so it never touches the
user's real keychain. The keyring package is optional, and a machine may
have no usable keychain at all (headless Linux, WSL): both surface as
:class:`LLMError`, which every command maps to exit 1 with the message
instead of a traceback.

Key naming (:func:`swatplus_studio.llm.credentials.key_name`):
``<provider>_api_key`` inside the ``swatplus-ai`` keyring service, so a
single keyring inspection shows every stored key.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager

import typer

from swatplus_studio.llm import credentials
from swatplus_studio.llm.credentials import PROVIDERS, key_name
from swatplus_studio.llm.interface import LLMError
from swatplus_studio.llm.tokens import TokenStore

app = typer.Typer(
    name="config",
    help="Manage per-provider API keys for SWAT+ai.",
    no_args_is_help=True,
)


def _validate_provider(provider: str) -> str:
    """Accept only the known providers; exit 2 otherwise (typer convention)."""
    normalized = provider.strip().lower()
    if normalized not in PROVIDERS:
        typer.echo(f"unknown provider {provider!r}; expected one of {', '.join(PROVIDERS)}")
        raise typer.Exit(code=2)
    return normalized


@contextmanager
def _store() -> Iterator[TokenStore]:
    """Yield the active token store; any :class:`LLMError` becomes exit 1.

    Covers both opening the store (keyring missing, no keychain backend)
    and the reads / writes made inside the ``with`` block (a keychain that
    fails at runtime), so neither ends in a traceback.
    """
    try:
        yield credentials.default_store()
    except LLMError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc


@app.command("set-key")
def set_key(
    provider: str = typer.Argument(..., help="Provider id: anthropic | openai."),
    key: str | None = typer.Argument(
        None,
        help=(
            "API key. Omit it to be prompted with hidden input (recommended: "
            "keeps the key out of shell history). Pass '-' to read it from stdin."
        ),
        show_default=False,
    ),
) -> None:
    """Persist an API key for ``provider`` to the OS keychain.

    Run ``swatplus-studio config set-key <provider>`` and paste the key at
    the hidden prompt.
    """
    normalized = _validate_provider(provider)
    # Open the store first so a missing keyring install (or an unusable
    # keychain) fails before the user is asked to paste a secret.
    with _store() as store:
        if key is None:
            key = typer.prompt(f"{normalized} API key", hide_input=True)
        elif key == "-":
            key = sys.stdin.read()
        trimmed = key.strip()
        if not trimmed:
            typer.echo("API key is empty after stripping whitespace; refusing to store.")
            raise typer.Exit(code=2)
        store.set(key_name(normalized), trimmed)
    typer.echo(f"{normalized}: key stored ({len(trimmed)} chars).")


@app.command("show-key")
def show_key(
    provider: str = typer.Argument(..., help="Provider id: anthropic | openai."),
) -> None:
    """Report whether a key is stored; never echoes the key itself."""
    normalized = _validate_provider(provider)
    with _store() as store:
        value = store.get(key_name(normalized))
    typer.echo(f"{normalized}: {'present' if value else 'unset'}")


@app.command("delete-key")
def delete_key(
    provider: str = typer.Argument(..., help="Provider id: anthropic | openai."),
) -> None:
    """Remove the stored key for ``provider`` (idempotent)."""
    normalized = _validate_provider(provider)
    with _store() as store:
        store.delete(key_name(normalized))
    typer.echo(f"{normalized}: key removed (if any).")


@app.command("status")
def status() -> None:
    """Print one line per known provider: ``<provider>: present|unset``."""
    with _store() as store:
        present = {provider: bool(store.get(key_name(provider))) for provider in PROVIDERS}
    for provider, is_set in present.items():
        typer.echo(f"{provider}: {'present' if is_set else 'unset'}")


__all__ = ["app"]
