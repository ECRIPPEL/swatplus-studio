"""Adversarial tests for the telemetry redact utility.

The redactor runs against every emitted payload, so false negatives
(leaking a real key) are much worse than false positives (redacting a
harmless long hash). Each dirty pattern gets its own test so a
regression points straight at the pattern that broke.
"""

from __future__ import annotations

from pathlib import Path

from swatplus_studio.telemetry.redact import REDACTED_MARKER, redact


def test_anthropic_key_is_redacted() -> None:
    dirty = "token: sk-ant-abc123def456ghi789jkl012mno"
    assert redact(dirty) == f"token: {REDACTED_MARKER}"


def test_openai_key_is_redacted() -> None:
    assert redact("sk-abcdef0123456789abcdef0123") == REDACTED_MARKER


def test_openai_hyphenated_key_caught_by_token_fallback() -> None:
    # sk-proj-... is not matched by the strict sk-[alnum]{20,} pattern,
    # but the generic token regex catches the full run because hyphens
    # are token-alphabet characters.
    assert redact("sk-proj-abc123def456ghi789jklmno") == REDACTED_MARKER


def test_email_is_redacted() -> None:
    assert redact("contact me at alice.jones@example.com please") == (
        f"contact me at {REDACTED_MARKER} please"
    )


def test_windows_path_collapsed_to_basename() -> None:
    assert redact("opened C:\\Users\\alice\\project\\file.txt") == "opened file.txt"


def test_posix_path_collapsed_to_basename() -> None:
    assert redact("reading /home/alice/project/TxtInOut/time.sim") == "reading time.sim"


def test_path_object_collapsed_to_basename() -> None:
    assert redact(Path("/home/alice/project/file.txt")) == "file.txt"


def test_long_hex_token_is_redacted() -> None:
    assert redact("hash: deadbeef1234567890cafe1234567890") == f"hash: {REDACTED_MARKER}"


def test_base64_token_is_redacted() -> None:
    assert redact("payload dGVzdGluZ3Rlc3RpbmdkYXRhY29yZWhlcmU=") == (f"payload {REDACTED_MARKER}")


def test_clean_english_passes_through() -> None:
    phrase = "This is a normal sentence explaining the SWAT+ water balance."
    assert redact(phrase) == phrase


def test_short_identifier_passes_through() -> None:
    # 10 chars — under the token-length threshold, no prefix, not an email.
    assert redact("sta001.pcp") == "sta001.pcp"


def test_long_digitless_identifier_passes_through() -> None:
    # 24+ chars but all letters + underscore — looks like a long Python
    # symbol, not a secret. Real API keys / SHA / base64 always contain
    # digits, so the token regex requires one before redacting.
    assert redact("setup.object_count_consistency") == "setup.object_count_consistency"
    assert redact("class BasinSimulationPipelineConfig:") == "class BasinSimulationPipelineConfig:"


def test_url_is_not_misread_as_posix_path() -> None:
    # Scheme-prefixed URLs must not trigger path redaction (their leading
    # ``/`` is preceded by ``:`` or another ``/``).
    url = "see https://example.com/docs/index.html for details"
    assert redact(url) == url


def test_non_string_scalars_pass_through() -> None:
    assert redact(42) == 42
    assert redact(3.14) == 3.14
    assert redact(True) is True
    assert redact(None) is None


def test_redact_walks_nested_structures() -> None:
    dirty = {
        "email": "x@y.co",
        "path": "/home/u/f.txt",
        "nested": [
            {"key": "sk-ant-abcdefghij1234567890abcdef"},
            ("leave", "alone", 12),
        ],
        "tuple": ("/tmp/session/data.csv", 7),
    }
    clean = redact(dirty)
    assert clean == {
        "email": REDACTED_MARKER,
        "path": "f.txt",
        "nested": [
            {"key": REDACTED_MARKER},
            ("leave", "alone", 12),
        ],
        "tuple": ("data.csv", 7),
    }
    # Ensure tuples are rebuilt as tuples (not lists).
    assert isinstance(clean["tuple"], tuple)


def test_dated_model_id_survives_in_identifier_fields() -> None:
    # 25 chars with digits: the token heuristic would erase it, but model
    # ids are public identifiers and ``model`` is an exempt field.
    fields = {
        "provider": "anthropic",
        "model": "claude-haiku-4-5-20251001",
        "finish_reason": "stop",
    }
    assert redact(fields) == fields


def test_api_keys_in_identifier_fields_are_still_redacted() -> None:
    dirty = {
        "model": "sk-ant-abc123def456ghi789jkl012mno",
        "provider": "sk-proj-abc123def456ghi789jklmno",
        "rule_id": "sk-abcdef0123456789abcdef0123",
    }
    assert redact(dirty) == dict.fromkeys(dirty, REDACTED_MARKER)


def test_identifier_exemption_is_scoped_to_field_name() -> None:
    # Outside the identifier fields the token heuristic still applies,
    # so the same string in a free-form field is redacted.
    assert redact({"message": "claude-haiku-4-5-20251001"}) == {"message": REDACTED_MARKER}
    assert redact("claude-haiku-4-5-20251001") == REDACTED_MARKER


def test_windows_path_with_spaces_collapses_to_basename() -> None:
    # The old pattern stopped at the first space and leaked the rest:
    # ``C:\Users\Jane Doe\proj`` became ``Jane Doe\proj``.
    assert redact(r"opened C:\Users\Jane Doe\proj") == "opened proj"
    assert redact(r"C:\Program Files\SWAT+\Jane Doe\TxtInOut\file.cio") == "file.cio"


def test_prose_after_a_spaced_path_survives() -> None:
    assert redact(r"opened C:\Users\Jane Doe\proj for reading") == "opened proj for reading"


def test_two_windows_paths_in_one_sentence() -> None:
    assert redact(r"copied C:\tmp\x to D:\other dir\y now") == "copied x to y now"


def test_windows_path_with_forward_slashes() -> None:
    assert redact("C:/Users/Jane Doe/proj/TxtInOut") == "TxtInOut"


def test_unc_path_collapsed_to_basename() -> None:
    unc = "\\\\fileserver\\shared data\\basins\\uru\\file.cio"
    assert unc.startswith("\\\\fileserver")
    assert redact(f"read {unc}") == "read file.cio"
    assert redact("see \\\\srv\\share now") == "see share now"


def test_forward_slash_unc_path_collapsed_to_basename() -> None:
    assert redact("//fileserver/shared data/basins/uru") == "uru"


def test_quoted_paths_keep_their_quotes() -> None:
    assert redact(r'"C:\Users\Jane Doe\proj" was missing') == '"proj" was missing'
    assert redact(r"'C:\Users\Jane Doe\proj' was missing") == "'proj' was missing"


def test_repr_of_a_windows_path_with_doubled_backslashes() -> None:
    # ``str(exc)`` of an OSError carries the path's repr, backslashes doubled.
    dirty = "FileNotFoundError: " + repr(r"C:\Users\Jane Doe\proj\file.cio")
    assert redact(dirty) == "FileNotFoundError: 'file.cio'"


def test_apostrophe_inside_a_directory_name() -> None:
    assert redact(r"C:\Users\O'Brien\proj") == "proj"


def test_posix_path_with_spaces_collapses_to_basename() -> None:
    assert redact("reading /home/Jane Doe/proj/time.sim now") == "reading time.sim now"
    assert redact("/Users/jane/Library/Application Support/swat/x.txt") == "x.txt"


def test_multiline_text_keeps_other_lines() -> None:
    dirty = "first line\n" + r"C:\Users\Jane Doe\proj" + "\nlast line"
    assert redact(dirty) == "first line\nproj\nlast line"


def test_relative_paths_and_unit_ratios_pass_through() -> None:
    assert redact("a/b/c relative stays") == "a/b/c relative stays"
    assert redact("I/O docs and m3/s units") == "I/O docs and m3/s units"


def test_spaced_path_in_identifier_field_is_still_shortened() -> None:
    # Identifier fields skip only the token heuristic, not path redaction.
    assert redact({"model": r"C:\Users\Jane Doe\models\local.gguf"}) == {"model": "local.gguf"}
