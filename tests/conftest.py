"""Suite-wide isolation: no real network, cwd, home dir or OS keyring.

These autouse guards apply to every test in the suite, including test
packages that never thought about isolation:

* ``_isolated_cwd``: each test runs with its ``tmp_path`` as the working
  directory. Code that defaults to cwd-relative locations (the
  ``swatplus_studio_v1/`` state dir with session logs and the retrieval cache)
  writes into the per-test sandbox instead of the repo or wherever
  pytest was launched from. Commands that analyse a project write into
  that project's own ``swatplus_studio_v1/``, so ``_fixtures_stay_clean``
  fails a test that leaves one behind in a committed fixture: copy the
  fixture to ``tmp_path`` first.
* ``_block_real_network``: the real httpx transports are replaced with a
  stub that fails the test. ``pytest.fail`` raises a ``BaseException``,
  so the failure escapes the ``except Exception`` handlers the retrieval
  and LLM layers use to degrade gracefully; any attempt is also
  re-checked at teardown in case something swallowed it anyway.
  ``httpx.MockTransport``, Starlette's ``TestClient`` transport and tests
  that monkeypatch ``httpx.get`` never reach these transports, so they
  keep working.
* ``isolated_home``: the home directory is a per-test empty folder
  (``Path.home()``, ``HOME`` and ``USERPROFILE`` all point at it) and
  ``XDG_CONFIG_HOME`` / ``SWATPLUS_STUDIO_NO_LOG`` are cleared, so no test
  reads or writes the real ``~/.swatplus-ai/config.toml``, and a
  developer's own telemetry setting cannot change test outcomes.
  Request it by name for the path.
* ``reset_telemetry_state``: the telemetry module keeps process-wide
  state (default sink, session id, pre-configure buffer, one-shot
  failure flag, per-session enable cache). Each test starts from a
  clean slate; otherwise whichever test ran first would own the session
  id for the rest of the run.
* ``memory_token_store``: :func:`swatplus_studio.llm.credentials.default_store`
  returns a fresh :class:`MemoryTokenStore`; the ``config`` sub-app and
  the root CLI both resolve the store through that one function. Request
  the fixture by name to get a handle on that store.

Opt-in fixtures live here because several packages share them:

* ``enable_telemetry``: forces telemetry on regardless of env or config.
* ``no_real_retrieval``: short-circuits the grounding layer's retrieval
  step. ``tests/cli`` and ``tests/modules`` autouse it from their own
  conftest; grounding unit tests in ``tests/prompts`` do not, because
  they exercise that step directly.
* ``primed_cache``: a retrieval cache directory pre-populated with the
  committed I/O docs excerpt, so :func:`swatplus_studio.retrieval.retrieve`
  runs BM25 for real without fetching anything.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, NoReturn

import httpx
import pytest

import swatplus_studio.telemetry as telemetry
from swatplus_studio.diagnostics.finding import Finding
from swatplus_studio.llm.tokens import MemoryTokenStore
from swatplus_studio.prompts.builder import StaticPassage
from swatplus_studio.retrieval.sources.io_docs import IO_DOCS_URL

_FIXTURES_DIR = Path(__file__).parent / "fixtures"
_IO_DOCS_EXCERPT = Path(__file__).parent / "retrieval" / "fixtures" / "io_docs_excerpt.txt"


def _fixture_state_dirs() -> set[Path]:
    return {p for p in _FIXTURES_DIR.glob("*/swatplus_studio_v1") if p.is_dir()}


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _fixtures_stay_clean() -> Iterator[None]:
    before = _fixture_state_dirs()
    yield
    created = sorted(_fixture_state_dirs() - before)
    if created:
        pytest.fail(
            "test wrote a swatplus_studio_v1 state dir into committed fixtures: "
            f"{', '.join(str(p) for p in created)}; copy the fixture to tmp_path first"
        )


@pytest.fixture(autouse=True)
def _block_real_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    attempts: list[str] = []

    def _refuse(request: httpx.Request) -> NoReturn:
        target = f"{request.method} {request.url}"
        attempts.append(target)
        pytest.fail(
            f"test attempted a real HTTP request ({target}); use httpx.MockTransport, "
            "a primed cache, or the no_real_retrieval fixture instead"
        )

    def _sync(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        _refuse(request)

    async def _async(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        _refuse(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _sync)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _async)
    yield
    if attempts:
        pytest.fail(f"real HTTP request(s) attempted during the test: {', '.join(attempts)}")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    # ``Path.home()`` reads USERPROFILE on Windows and HOME elsewhere; the
    # env vars also cover ``os.path.expanduser`` and child processes.
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    # The desktop app's own folder (the SWAT+ executable chosen per project is kept there).
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("SWATPLUS_STUDIO_NO_LOG", raising=False)
    return home


@pytest.fixture(autouse=True)
def reset_telemetry_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "_DEFAULT_SINK", None)
    monkeypatch.setattr(telemetry, "_SESSION_ID", None)
    monkeypatch.setattr(telemetry, "_BUFFER", deque(maxlen=telemetry._BUFFER_MAXLEN))
    monkeypatch.setattr(telemetry, "_SINK_FAILURE_WARNED", False)
    monkeypatch.setattr(telemetry, "_ENABLED_CACHE", None)


@pytest.fixture
def enable_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force ``config.is_enabled`` to return True regardless of env or config."""

    def _always_enabled(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr("swatplus_studio.telemetry.config.is_enabled", _always_enabled)


@pytest.fixture(autouse=True)
def memory_token_store(monkeypatch: pytest.MonkeyPatch) -> MemoryTokenStore:
    # Single patch point: ``config_cli`` and ``cli`` both call
    # ``credentials.default_store()`` through the module attribute.
    store = MemoryTokenStore()
    monkeypatch.setattr("swatplus_studio.llm.credentials.default_store", lambda: store)
    return store


@pytest.fixture
def no_real_retrieval(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the grounding retrieval step to return no passages.

    ``build_grounded_module1_prompt`` calls
    :func:`retrieve_passages_for_findings` by module-local name, so a
    single ``monkeypatch.setattr`` of that attribute fully short-circuits
    retrieval in every LLM-path test (no fetch, no BM25 index build, no
    cache dir churn). Tests that want specific passages re-patch the same
    attribute; ``monkeypatch`` undoes in LIFO order, so the per-test patch
    wins for the duration of that test.
    """

    def _empty(
        findings: Sequence[Finding],
        **_kwargs: Any,
    ) -> tuple[StaticPassage, ...]:
        del findings
        return ()

    monkeypatch.setattr("swatplus_studio.prompts.grounding.retrieve_passages_for_findings", _empty)

    def _empty_question(question: str, **_kwargs: Any) -> tuple[StaticPassage, ...]:
        del question
        return ()

    # Chat turns retrieve per question (``swatplus_studio.modules.chat`` calls it
    # through the module, so this one patch covers them too).
    monkeypatch.setattr(
        "swatplus_studio.prompts.grounding.retrieve_passages_for_question", _empty_question
    )

    def _empty_terms(terms: Sequence[str], **_kwargs: Any) -> tuple[StaticPassage, ...]:
        del terms
        return ()

    # The Module 2 prompt also searches the calibrated parameters' names.
    monkeypatch.setattr(
        "swatplus_studio.prompts.grounding.retrieve_passages_for_terms", _empty_terms
    )
    # Chat turns search the SWAT+ names of their context.
    monkeypatch.setattr(
        "swatplus_studio.prompts.grounding.retrieve_passages_for_context", _empty_terms
    )


@pytest.fixture
def primed_cache(tmp_path: Path) -> Path:
    """Return a cache_dir pre-populated with the committed I/O docs excerpt.

    The manifest SHA matches the payload, so the fetcher's cache check
    succeeds and ``retrieve`` never attempts a download.
    """
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    payload = _IO_DOCS_EXCERPT.read_bytes()
    (cache_dir / "llms-full.txt").write_bytes(payload)
    manifest = {
        "url": IO_DOCS_URL,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "page_count": 1,
        "fetched_at": "2026-04-21T00:00:00Z",
    }
    (cache_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return cache_dir


@pytest.fixture(scope="session")
def finished_calibration(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The YAML and the folder of a small calibration run to the end with the fake SWAT+.

    Run once per session (a few seconds); tests that change the folder
    copy it first.
    """
    from swatplus_studio.calibration.config import load_config
    from swatplus_studio.calibration.driver import run_calibration
    from tests.calibration.project import write_setup

    yaml_path = write_setup(tmp_path_factory.mktemp("calibration"))
    return yaml_path, run_calibration(load_config(yaml_path)).root
