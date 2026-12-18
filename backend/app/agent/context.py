"""Per-question state shared by the agent's tools and the citation verifier."""

import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from app.db import RepoRecord
from app.ingestion.github import RepoRef
from app.retrieval.embeddings import Embedder
from app.retrieval.hybrid import HybridRetriever


class SeenRanges:
    """Line ranges the agent has been shown, per file, merged into disjoint intervals.

    A citation is only trusted if it points at lines the agent actually read in this turn. Tools
    may run in parallel worker threads, so updates are locked.
    """

    def __init__(self) -> None:
        self._ranges: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self._lock = threading.Lock()

    def add(self, path: str, start: int, end: int) -> None:
        if end < start:
            return
        with self._lock:
            merged: list[tuple[int, int]] = []
            for s, e in sorted([*self._ranges[path], (start, end)]):
                if merged and s <= merged[-1][1] + 1:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], e))
                else:
                    merged.append((s, e))
            self._ranges[path] = merged

    def ranges(self, path: str) -> list[tuple[int, int]]:
        return list(self._ranges.get(path, []))

    def contains(self, path: str, start: int, end: int) -> bool:
        return any(s <= start and end <= e for s, e in self._ranges.get(path, []))

    def best_overlap(self, path: str, start: int, end: int) -> tuple[int, int] | None:
        """The largest part of start..end that was seen, or None if none of it was."""
        best: tuple[int, int] | None = None
        for s, e in self._ranges.get(path, []):
            lo, hi = max(s, start), min(e, end)
            if lo <= hi and (best is None or hi - lo > best[1] - best[0]):
                best = (lo, hi)
        return best

    def __bool__(self) -> bool:
        return bool(self._ranges)


@dataclass
class RepoContext:
    repo: RepoRecord
    root: Path
    retriever: HybridRetriever
    # None when query embeddings can't be used (no key, or a different model than the index).
    embedder: Embedder | None
    seen: SeenRanges = field(default_factory=SeenRanges)

    @property
    def ref(self) -> RepoRef:
        return RepoRef(owner=self.repo.owner, name=self.repo.name, ref=self.repo.ref)

    def github_url(self, path: str, start: int, end: int) -> str | None:
        if not self.repo.commit_sha:
            return None
        return self.ref.blob_url(self.repo.commit_sha, path, start, end)
