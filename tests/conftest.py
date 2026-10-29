"""Suite-wide isolation: no real network, no writes to the cwd, no OS keyring.

Three autouse guards apply to every test in the suite, including test
packages that never thought about isolation:

* ``_isolated_cwd``: each test runs with its ``tmp_path`` as the working
  directory. Code that defaults to cwd-relative locations (the
  ``.swatplus-ai/`` state dir with session logs and the retrieval cache)
  writes into the per-test sandbox instead of the repo or wherever
  pytest was launched from. Commands that analyse a project write into
  that project's own ``.swatplus-ai/``, so ``_fixtures_stay_clean``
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
* ``memory_token_store``: ``_default_store`` returns a fresh
  :class:`MemoryTokenStore` in both the ``config`` sub-app and the root
  CLI. Request the fixture by name to get a handle on that store.

Two opt-in fixtures live here because several packages share them:

* ``no_real_retrieval``: short-circuits the grounding layer's retrieval
  step. ``tests/cli`` and ``tests/modules`` autouse it from their own
  conftest; grounding unit tests in ``tests/prompts`` do not, because
  they exercise that step directly.
* ``primed_cache``: a retrieval cache directory pre-populated with the
  committed I/O docs excerpt, so :func:`swatplus_ai.retrieval.retrieve`
  runs BM25 for real without fetching anything.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, NoReturn

import httpx
import pytest

from swatplus_ai.diagnostics.finding import Finding
from swatplus_ai.llm.tokens import MemoryTokenStore
from swatplus_ai.prompts.builder import StaticPassage
from swatplus_ai.retrieval.sources.io_docs import IO_DOCS_URL

_FIXTURES_DIR = Path(__file__).parent / "fixtures"
_IO_DOCS_EXCERPT = Path(__file__).parent / "retrieval" / "fixtures" / "io_docs_excerpt.txt"


def _fixture_state_dirs() -> set[Path]:
    return {p for p in _FIXTURES_DIR.glob("*/.swatplus-ai") if p.is_dir()}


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
            "test wrote a .swatplus-ai state dir into committed fixtures: "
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
def memory_token_store(monkeypatch: pytest.MonkeyPatch) -> MemoryTokenStore:
    # ``swatplus_ai.cli`` imports ``_default_store`` by name, so both
    # module attributes need the patch.
    store = MemoryTokenStore()
    monkeypatch.setattr("swatplus_ai.config_cli._default_store", lambda: store)
    monkeypatch.setattr("swatplus_ai.cli._default_store", lambda: store)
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

    monkeypatch.setattr("swatplus_ai.prompts.grounding.retrieve_passages_for_findings", _empty)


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
