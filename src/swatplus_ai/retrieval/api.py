"""Public retrieval entry point: :func:`retrieve`.

Orchestrates the three retrieval primitives (fetcher
:mod:`swatplus_ai.retrieval.sources.io_docs`, chunker
:mod:`swatplus_ai.retrieval.chunking.io_spec`, and BM25 index
:mod:`swatplus_ai.retrieval.index.bm25`) behind a single stable
signature. Module 1 consumes it through
:mod:`swatplus_ai.prompts.grounding`.

The contract is deliberately narrow: one source (SWAT+ I/O spec), one
ranker (BM25), one handle shape (``doc:io:<file>:<slug>`` or the
sub-chunk variant with a fourth segment). Embeddings, hybrid rerank,
and a SWAT Literature Database source would arrive as new public entry
points, not as extra kwargs on this one.

Loaded indexes are memoised in-process per ``(cache dir, corpus
SHA-256)``: a ``check`` run issues one query per rule, and only the
first one pays for unpickling the index.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from swatplus_ai.project_state import project_retrieval_cache_dir
from swatplus_ai.retrieval.chunking.io_spec import chunk_io_docs
from swatplus_ai.retrieval.index.bm25 import BM25Index
from swatplus_ai.retrieval.sources.io_docs import IO_DOCS_URL, fetch_io_docs, read_manifest
from swatplus_ai.retrieval.types import Chunk, RetrievedPassage

_LOG = logging.getLogger(__name__)

_INDEX_FILENAME: Final = "bm25_index.pkl"

_INDEX_MEMO: dict[tuple[str, str], BM25Index] = {}
"""Loaded indexes keyed by ``(absolute cache dir, corpus sha256)``."""


def retrieve(
    query: str,
    k: int = 5,
    filters: Mapping[str, Any] | None = None,
    *,
    cache_dir: Path | None = None,
) -> tuple[RetrievedPassage, ...]:
    """Top-``k`` passage retrieval over the SWAT+ I/O spec corpus.

    First call from a cold ``cache_dir`` fetches every part of the
    gitbook ``llms-full.txt`` dump, chunks it into retrievable sections,
    builds a BM25 index, and persists everything under ``cache_dir``.
    Subsequent calls reuse the cached corpus + index whenever the
    corpus SHA-256 still matches, and calls in the same process reuse
    the already-loaded index. A corpus refresh (new gitbook content)
    automatically invalidates and rebuilds the index.

    :param query: Free-form text query. Tokenised with the same rule
        the index used.
    :param k: Maximum number of passages to return. Passes with BM25
        score ``0`` are always dropped, so ``k`` is an upper bound.
    :param filters: Optional metadata equality predicate. The documented
        key is ``{"file": "<swatplus_file>"}``, which restricts results to
        chunks from a single SWAT+ file (e.g. ``"print.prt"``).
    :param cache_dir: Directory for the corpus + index cache. ``check``
        passes ``<project>/.swatplus-ai/cache/retrieval``; the default
        applies the same rule to the current directory
        (:func:`swatplus_ai.project_state.project_retrieval_cache_dir`).
        Tests pass a ``tmp_path``.
    :returns: Tuple of :class:`RetrievedPassage`, ordered by descending
        BM25 score. Empty when the query is empty, the corpus contains
        no matching tokens, or the filter eliminates every candidate.
    """
    resolved_cache = cache_dir if cache_dir is not None else _default_cache_dir()
    index = _load_index(resolved_cache)
    hits = index.search(query, k=k, filters=filters)
    return tuple(_to_passage(chunk, score) for chunk, score in hits)


def _default_cache_dir() -> Path:
    return project_retrieval_cache_dir(Path.cwd())


def _load_index(cache_dir: Path) -> BM25Index:
    """Return the BM25 index for ``cache_dir``, from memory, disk, or a rebuild."""
    corpus_path = fetch_io_docs(cache_dir)
    corpus_sha = _corpus_sha(cache_dir)
    memo_key = (os.path.abspath(cache_dir), corpus_sha)
    cached = _INDEX_MEMO.get(memo_key)
    if cached is not None:
        return cached
    index = _load_or_build_index(corpus_path, cache_dir / _INDEX_FILENAME, corpus_sha)
    # Drop the index of a previous corpus version for the same directory.
    for stale in [key for key in _INDEX_MEMO if key[0] == memo_key[0]]:
        del _INDEX_MEMO[stale]
    _INDEX_MEMO[memo_key] = index
    return index


def _corpus_sha(cache_dir: Path) -> str:
    # ``fetch_io_docs`` has just checked the corpus bytes against the
    # manifest (or rewritten both), so the manifest sha is the corpus sha.
    manifest = read_manifest(cache_dir)
    sha = manifest.get("sha256") if manifest is not None else None
    if not isinstance(sha, str):
        raise RuntimeError(f"retrieval cache manifest in {cache_dir} has no sha256")
    return sha


def _load_or_build_index(corpus_path: Path, index_path: Path, corpus_sha: str) -> BM25Index:
    if index_path.is_file():
        index = BM25Index()
        try:
            index.load(index_path)
        except Exception as exc:
            # A pickle from another version (moved class, upgraded
            # rank_bm25, truncated write) can fail in many ways; the
            # corpus is still on disk, so rebuilding is always safe.
            _LOG.info("rebuilding BM25 index at %s: %s: %s", index_path, type(exc).__name__, exc)
        else:
            if index.corpus_sha == corpus_sha:
                return index
    return _rebuild_index(corpus_path, index_path, corpus_sha)


def _rebuild_index(corpus_path: Path, index_path: Path, corpus_sha: str) -> BM25Index:
    chunks = chunk_io_docs(corpus_path, source_ref=IO_DOCS_URL)
    index = BM25Index()
    index.build(chunks)
    index.save(index_path, corpus_sha=corpus_sha)
    return index


def _to_passage(chunk: Chunk, score: float) -> RetrievedPassage:
    metadata = dict(chunk.metadata)
    source_ref = str(metadata.pop("source_ref", IO_DOCS_URL))
    return RetrievedPassage(
        handle=chunk.handle,
        text=chunk.text,
        score=score,
        source_ref=source_ref,
        metadata=metadata,
    )
