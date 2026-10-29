"""Pure redaction utility for telemetry event payloads.

Logs are written to disk and meant to be shareable by the user as-is for
bug reports — no secondary scrub step. :func:`redact` walks an arbitrary
Python object and rewrites anything that looks like a secret, absolute
path, email, or long opaque token. It is intentionally conservative:
false positives (redacting a harmless hash) are fine, false negatives
(leaking a real API key) are not.

Patterns, applied to every string in order:

1. Anthropic-style keys (``sk-ant-…``) and OpenAI-style keys (``sk-…``)
   → ``<REDACTED>``.
2. Email addresses → ``<REDACTED>``.
3. Absolute paths → basename: Windows drive paths (``C:\\…`` or
   ``C:/…``), UNC paths (``\\\\server\\share\\…`` or
   ``//server/share/…``) and POSIX paths (``/foo/bar/…``). Directory
   components may contain spaces (``C:\\Users\\Jane Doe\\proj`` →
   ``proj``); the final component ends at whitespace, so prose after a
   path survives.
4. Long opaque hex / base64 tokens (≥24 chars, word-bounded, with at
   least one digit inside the run) → ``<REDACTED>``. Runs last so it
   can't swallow basenames or path-internal components that have
   already been rewritten. The digit requirement lets long symbolic
   identifiers (rule ids like ``setup.object_count_consistency``,
   class names like ``BasinSimulationPipelineConfig``) pass through —
   real API keys, SHA hashes, and base64 tokens always contain digits.

Non-string scalars (``int``, ``float``, ``bool``, ``None``) pass through
unchanged; :class:`pathlib.Path` objects are shortened to their basename
string; ``dict`` / ``list`` / ``tuple`` are recursed and rebuilt.

Identifier fields: string values under the dict keys in
:data:`IDENTIFIER_FIELDS` (``model``, ``provider``, ``rule_id``, ...)
skip pattern 4 only. A dated model id such as
``claude-haiku-4-5-20251001`` is a public, non-secret value that the
token heuristic would otherwise erase from every ``llm_call`` event.
Patterns 1-3 still run on those fields, so an API key that ends up in
one of them is redacted all the same.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

REDACTED_MARKER = "<REDACTED>"

_ANTHROPIC_KEY = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")
# Scoped OpenAI keys (``sk-proj-...``, ``sk-svcacct-...``, ``sk-admin-...``)
# have a hyphen after the scope, which stops ``_OPENAI_KEY``. Elsewhere the
# token heuristic catches them, but identifier fields skip that heuristic,
# so they need an explicit pattern.
_OPENAI_SCOPED_KEY = re.compile(r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}")
_OPENAI_KEY = re.compile(r"sk-[A-Za-z0-9]{20,}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Path components. A *directory* component may contain inner spaces
# (``Jane Doe``, ``Program Files``) and apostrophes (``O'Brien``) but cannot
# start or end with a space or a quote: that keeps the prose between two
# paths (``C:\a\b to D:\c``) and a closing quote (``'C:\x\y'``) out of
# the match. The *final* component stops at whitespace or a quote, so the
# text after a path is never swallowed. Windows components also stop at
# the characters Windows forbids in names (``<>:"|?*``); separators may
# repeat, which covers the doubled backslashes of a Python ``repr``.
_WIN_DIR = r"[^\s\\/\"'<>|*?:](?:[^\\/\"<>|*?:\r\n\t]*[^\s\\/\"'<>|*?:])?"
_WIN_LAST = r"[^\s\\/\"'<>|*?:]*"
_POSIX_DIR = r"[^\s/\"'](?:[^/\"\r\n\t]*[^\s/\"'])?"
_POSIX_LAST = r"[^\s/\"']+"
# Windows drive path: drive letter + separator + components. The lookbehind
# excludes URL schemes like ``https://…``, where the ``s:`` would otherwise
# look like a drive letter.
_WIN_PATH = re.compile(rf"(?<![A-Za-z])[A-Za-z]:[\\/]+(?:{_WIN_DIR}[\\/]+)*{_WIN_LAST}")
# UNC path: ``\\server\share\…`` (or with forward slashes). The lookbehind
# keeps the ``//`` of ``https://host/…`` from reading as a UNC prefix.
_UNC_PATH = re.compile(
    rf"(?<![A-Za-z0-9:\\/])(?:\\\\|//)[^\s\\/\"']+[\\/]+(?:{_WIN_DIR}[\\/]+)*{_WIN_LAST}"
)
# POSIX: leading slash not preceded by an identifier char (so URLs like
# ``https://…`` and relative paths like ``a/b/c`` don't match), then at
# least one ``component/`` group, then a final component.
_POSIX_PATH = re.compile(rf"(?<![A-Za-z0-9._/])/(?:{_POSIX_DIR}/+)+{_POSIX_LAST}")
# Hex/base64 run of 24+ chars, word-bounded against the same alphabet so
# we don't bite off a fragment of a longer identifier. A digit is required
# inside the run so long symbolic identifiers — rule ids like
# ``setup.object_count_consistency`` or Python names like
# ``BasinSimulationPipelineConfig`` — pass through untouched; real API
# keys, SHA hashes, and base64 tokens always contain digits.
_TOKEN = re.compile(
    r"(?<![A-Za-z0-9+/=_-])(?=[A-Za-z0-9+/=_-]*[0-9])[A-Za-z0-9+/=_-]{24,}(?![A-Za-z0-9+/=_-])"
)

# Dict keys whose string values are public identifiers, never secrets.
# They skip the ``_TOKEN`` heuristic (which would erase dated model ids)
# but still go through the API-key, email and path patterns.
IDENTIFIER_FIELDS: frozenset[str] = frozenset(
    {"event_type", "finish_reason", "model", "provider", "rule_id"}
)


def _path_to_basename(match: re.Match[str]) -> str:
    # pathlib's .name is OS-dependent (a POSIX Path won't split backslashes),
    # so split on both separators manually to stay cross-platform.
    raw = match.group(0).rstrip("\\/")
    parts = [p for p in re.split(r"[\\/]", raw) if p]
    return parts[-1] if parts else raw


def _redact_string(value: str, *, token_heuristic: bool = True) -> str:
    value = _ANTHROPIC_KEY.sub(REDACTED_MARKER, value)
    value = _OPENAI_SCOPED_KEY.sub(REDACTED_MARKER, value)
    value = _OPENAI_KEY.sub(REDACTED_MARKER, value)
    value = _EMAIL.sub(REDACTED_MARKER, value)
    value = _UNC_PATH.sub(_path_to_basename, value)
    value = _WIN_PATH.sub(_path_to_basename, value)
    value = _POSIX_PATH.sub(_path_to_basename, value)
    if token_heuristic:
        value = _TOKEN.sub(REDACTED_MARKER, value)
    return value


def _redact_field(key: Any, value: Any) -> Any:
    if isinstance(value, str) and key in IDENTIFIER_FIELDS:
        return _redact_string(value, token_heuristic=False)
    return redact(value)


def redact(obj: Any) -> Any:
    """Return a deep copy of ``obj`` with secret-shaped strings scrubbed."""
    if isinstance(obj, str):
        return _redact_string(obj)
    if isinstance(obj, Path):
        return obj.name
    if isinstance(obj, dict):
        return {k: _redact_field(k, v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(redact(v) for v in obj)
    return obj


__all__ = ["IDENTIFIER_FIELDS", "REDACTED_MARKER", "redact"]
