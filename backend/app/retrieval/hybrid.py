"""Hybrid retrieval: dense (embeddings) + keyword (BM25), merged with reciprocal rank fusion."""

import threading
from dataclasses import dataclass

from app.ingestion.chunker import Chunk
from app.retrieval.embeddings import Embedder
from app.retrieval.keyword import KeywordIndex
from app.retrieval.store import VectorStore

RRF_K = 60


def reciprocal_rank_fusion(rankings: list[list[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Merge ranked ID lists: score(id) = sum over lists of 1 / (k + rank), rank starting at 1.

    RRF only uses ranks, so it needs no tuning to combine cosine similarities with BM25 scores,
    which live on different scales.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float
    dense_rank: int | None
    keyword_rank: int | None


class HybridRetriever:
    def __init__(self, store: VectorStore) -> None:
        self._store = store
        self._keyword: dict[str, KeywordIndex] = {}
        self._lock = threading.Lock()

    def _keyword_index(self, repo_id: str) -> KeywordIndex:
        with self._lock:
            index = self._keyword.get(repo_id)
        if index is None:
            index = KeywordIndex(self._store.all_chunks(repo_id))
            with self._lock:
                self._keyword[repo_id] = index
        return index

    def keyword_search(self, repo_id: str, query: str, k: int = 8) -> list[SearchHit]:
        """BM25 only, for when query embeddings are unavailable (no key, rate limited...)."""
        index = self._keyword_index(repo_id)
        return [
            SearchHit(index.chunks[cid], score, None, rank)
            for rank, (cid, score) in enumerate(index.search(query, k), start=1)
        ]

    def indexed_paths(self, repo_id: str) -> list[str]:
        """Sorted paths of every file that has at least one indexed chunk."""
        return sorted({c.path for c in self._keyword_index(repo_id).chunks.values()})

    def invalidate(self, repo_id: str) -> None:
        with self._lock:
            self._keyword.pop(repo_id, None)

    def search(
        self, repo_id: str, query: str, embedder: Embedder, k: int = 8, candidates: int = 30
    ) -> list[SearchHit]:
        keyword = self._keyword_index(repo_id)
        dense_ids = [
            cid for cid, _ in self._store.query(repo_id, embedder.embed_query(query), candidates)
        ]
        keyword_ids = [cid for cid, _ in keyword.search(query, candidates)]

        dense_rank = {cid: i for i, cid in enumerate(dense_ids, start=1)}
        keyword_rank = {cid: i for i, cid in enumerate(keyword_ids, start=1)}
        hits = []
        for cid, score in reciprocal_rank_fusion([dense_ids, keyword_ids])[:k]:
            chunk = keyword.chunks.get(cid)
            if chunk is not None:
                hits.append(SearchHit(chunk, score, dense_rank.get(cid), keyword_rank.get(cid)))
        return hits
