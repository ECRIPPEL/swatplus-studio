"""End-to-end pins for :func:`swatplus_ai.retrieval.retrieve`.

Every test primes the cache directory with the committed fixture and
a matching manifest (``primed_cache`` in ``tests/conftest.py``) so the
fetcher's SHA check short-circuits to the cache. No network traffic is
allowed: the root conftest's real-network guard fails any test that
reaches a real httpx transport, so the suite never silently depends on
gitbook uptime.
"""

from __future__ import annotations

import hashlib
import json
import pickle
from pathlib import Path

import pytest

from swatplus_ai.retrieval import RetrievedPassage, api, retrieve
from swatplus_ai.retrieval.index.bm25 import BM25Index
from swatplus_ai.retrieval.sources.io_docs import IO_DOCS_URL


def test_retrieve_end_to_end_returns_passages(primed_cache: Path) -> None:
    results = retrieve("day_start beginning day simulation", cache_dir=primed_cache)
    assert results, "expected at least one hit for day_start query"
    assert all(isinstance(passage, RetrievedPassage) for passage in results)
    top = results[0]
    assert top.handle.startswith("doc:io:")
    assert top.score > 0.0
    # source_ref is promoted out of metadata into the passage shape.
    assert top.source_ref.startswith("https://")
    assert "source_ref" not in top.metadata


def test_retrieve_respects_k(primed_cache: Path) -> None:
    results = retrieve("simulation", k=2, cache_dir=primed_cache)
    assert len(results) <= 2


def test_retrieve_with_file_filter(primed_cache: Path) -> None:
    results = retrieve(
        "day",
        k=5,
        filters={"file": "time.sim"},
        cache_dir=primed_cache,
    )
    assert results, "filter should still match at least one time.sim chunk"
    assert all(passage.metadata.get("file") == "time.sim" for passage in results)


def test_retrieve_scores_are_descending(primed_cache: Path) -> None:
    results = retrieve("print output", k=5, cache_dir=primed_cache)
    scores = [passage.score for passage in results]
    assert scores == sorted(scores, reverse=True)


def test_retrieve_caches_index_file_after_first_call(primed_cache: Path) -> None:
    index_path = primed_cache / "bm25_index.pkl"
    assert not index_path.exists()
    retrieve("day_start", cache_dir=primed_cache)
    assert index_path.is_file()


def test_retrieve_reuses_cached_index(primed_cache: Path) -> None:
    retrieve("day_start", cache_dir=primed_cache)
    index_path = primed_cache / "bm25_index.pkl"
    first_mtime = index_path.stat().st_mtime_ns
    # Second call with an identical corpus should not rebuild the index.
    retrieve("day_end", cache_dir=primed_cache)
    assert index_path.stat().st_mtime_ns == first_mtime


def test_retrieve_rebuilds_when_index_stale(primed_cache: Path) -> None:
    retrieve("day_start", cache_dir=primed_cache)
    index_path = primed_cache / "bm25_index.pkl"
    # Simulate a corpus change: overwrite corpus + manifest with a new
    # payload (still structurally valid markdown so the chunker works).
    new_payload = b"# time.sim\n\nA minimal replacement corpus.\n"
    (primed_cache / "llms-full.txt").write_bytes(new_payload)
    manifest = {
        "url": IO_DOCS_URL,
        "sha256": hashlib.sha256(new_payload).hexdigest(),
        "size_bytes": len(new_payload),
        "page_count": 1,
        "fetched_at": "2026-04-21T01:00:00Z",
    }
    (primed_cache / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    before = index_path.read_bytes()
    retrieve("time.sim", cache_dir=primed_cache)
    after = index_path.read_bytes()
    assert before != after, "index pickle should rebuild when corpus sha changes"


def test_retrieve_empty_query_returns_empty(primed_cache: Path) -> None:
    assert retrieve("", cache_dir=primed_cache) == ()


def test_retrieve_unknown_term_returns_empty(primed_cache: Path) -> None:
    assert retrieve("zzzzznonexistentterm", cache_dir=primed_cache) == ()


@pytest.fixture
def fresh_memo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start from an empty in-process index memo (as a new process would)."""
    monkeypatch.setattr(api, "_INDEX_MEMO", {})


def test_retrieve_memoizes_loaded_index(
    primed_cache: Path, fresh_memo: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    del fresh_memo
    retrieve("day_start", cache_dir=primed_cache)  # cold: builds + saves the pickle
    monkeypatch.setattr(api, "_INDEX_MEMO", {})  # simulate a new process
    loads: list[Path] = []
    real_load = BM25Index.load

    def _counting_load(self: BM25Index, path: Path) -> None:
        loads.append(path)
        real_load(self, path)

    monkeypatch.setattr(BM25Index, "load", _counting_load)
    first = retrieve("day_start", cache_dir=primed_cache)
    retrieve("day_end", cache_dir=primed_cache)
    retrieve("print output", cache_dir=primed_cache)
    # One unpickle for three queries; the memo serves the other two.
    assert loads == [primed_cache / "bm25_index.pkl"]
    assert first, "memoised index still answers queries"


def test_index_pickle_records_corpus_sha(primed_cache: Path, fresh_memo: None) -> None:
    del fresh_memo
    retrieve("day_start", cache_dir=primed_cache)
    manifest = json.loads((primed_cache / "manifest.json").read_text(encoding="utf-8"))
    index = BM25Index()
    index.load(primed_cache / "bm25_index.pkl")
    assert index.corpus_sha == manifest["sha256"]


@pytest.mark.parametrize(
    "stale_bytes",
    [
        # Class moved / renamed in a newer release: AttributeError on load.
        b"\x80\x04csimple_namespace_missing\nNoSuchClass\n)\x81.",
        b"\x80\x04cswatplus_ai.retrieval.types\nMovedChunk\n)\x81.",
        # Truncated write.
        b"\x80\x04\x95",
        # Not a dict at all.
        pickle.dumps(["chunks", "bm25"], protocol=4),
    ],
    ids=["missing-module", "moved-class", "truncated", "wrong-shape"],
)
def test_retrieve_rebuilds_from_incompatible_pickle(
    primed_cache: Path, fresh_memo: None, stale_bytes: bytes
) -> None:
    del fresh_memo
    index_path = primed_cache / "bm25_index.pkl"
    index_path.write_bytes(stale_bytes)
    results = retrieve("day_start beginning day simulation", cache_dir=primed_cache)
    assert results, "a stale pickle must be rebuilt, not break retrieval"
    rebuilt = BM25Index()
    rebuilt.load(index_path)
    assert rebuilt.size > 0


def test_retrieve_rebuilds_when_pickle_sha_is_stale(primed_cache: Path, fresh_memo: None) -> None:
    del fresh_memo
    stale = BM25Index()
    stale.build(())
    stale.save(primed_cache / "bm25_index.pkl", corpus_sha="0" * 64)
    assert retrieve("day_start", cache_dir=primed_cache), "stale index must be rebuilt"


def test_default_cache_dir_is_inside_the_project_state_dir(tmp_path: Path) -> None:
    # The conftest makes tmp_path the cwd: a bare folder, so the state dir
    # is <cwd>/.swatplus-ai.
    assert api._default_cache_dir() == tmp_path / ".swatplus-ai" / "cache" / "retrieval"
