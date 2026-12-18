"""The indexing pipeline: clone -> scan -> chunk -> embed -> store.

Each repo is indexed in a background asyncio task. Blocking work (scanning, parsing, embedding
calls, Chroma writes) runs in worker threads so the API stays responsive, and every stage change
is saved to SQLite and published to SSE subscribers.
"""

import asyncio
import contextlib
import logging
import math
import shutil
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path

from app.config import Settings
from app.db import Database, RepoRecord, RepoStatus
from app.ingestion.chunker import Chunk, chunk_file
from app.ingestion.filters import scan_repository
from app.ingestion.github import CloneError, RepoRef, shallow_clone
from app.ingestion.progress import ProgressBroker
from app.retrieval.embeddings import Embedder, EmbeddingError, RateLimitedError
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.ratelimit import SlidingWindowLimiter, batch_by_tokens, estimate_tokens
from app.retrieval.store import VectorStore

log = logging.getLogger(__name__)

Cloner = Callable[[RepoRef, Path, float], Awaitable[str]]


class IndexingError(RuntimeError):
    """A failure whose message is safe to show to users."""


class IndexingService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        store: VectorStore,
        retriever: HybridRetriever,
        broker: ProgressBroker,
        embedder_factory: Callable[[], Embedder],
        cloner: Cloner = shallow_clone,
    ) -> None:
        self.settings = settings
        self.db = db
        self.store = store
        self.retriever = retriever
        self.broker = broker
        self._embedder_factory = embedder_factory
        self._cloner = cloner
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._slots = asyncio.Semaphore(settings.max_concurrent_index_jobs)
        self._limiters: dict[str, SlidingWindowLimiter] = {}

    def repo_dir(self, repo_id: str) -> Path:
        return self.settings.data_dir / "repos" / repo_id

    # --- lifecycle -------------------------------------------------------------

    def start(self, repo: RepoRecord) -> None:
        task = asyncio.create_task(self._run(repo), name=f"index-{repo.id}")
        self._tasks[repo.id] = task
        task.add_done_callback(lambda _t, rid=repo.id: self._tasks.pop(rid, None))

    def is_running(self, repo_id: str) -> bool:
        return repo_id in self._tasks

    async def cancel(self, repo_id: str) -> None:
        task = self._tasks.get(repo_id)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def shutdown(self) -> None:
        for repo_id in list(self._tasks):
            await self.cancel(repo_id)

    async def delete(self, repo_id: str) -> None:
        await self.cancel(repo_id)
        await asyncio.to_thread(self.store.delete, repo_id)
        self.retriever.invalidate(repo_id)
        await asyncio.to_thread(shutil.rmtree, self.repo_dir(repo_id), True)
        self.db.delete_repo(repo_id)

    # --- the pipeline ----------------------------------------------------------

    def _update(self, repo_id: str, **fields) -> RepoRecord:
        record = self.db.update_repo(repo_id, **fields)
        self.broker.publish(record)
        return record

    async def _run(self, repo: RepoRecord) -> None:
        try:
            async with self._slots:
                await self._index(repo)
        except asyncio.CancelledError:
            raise
        except (IndexingError, CloneError, EmbeddingError) as exc:
            self._update(repo.id, status=RepoStatus.FAILED, error=str(exc), message="Failed")
        except Exception:
            log.exception("indexing %s failed", repo.id)
            self._update(
                repo.id,
                status=RepoStatus.FAILED,
                error="Unexpected error while indexing. See the server log for details.",
                message="Failed",
            )

    async def _index(self, repo: RepoRecord) -> None:
        s = self.settings
        ref = RepoRef(owner=repo.owner, name=repo.name, ref=repo.ref)
        dest = self.repo_dir(repo.id)
        embedder = self._embedder_factory()  # fail fast on a missing API key, before cloning

        self._update(repo.id, status=RepoStatus.CLONING, message=f"Cloning {ref.slug}", error=None)
        sha = await self._cloner(ref, dest, float(s.clone_timeout_s))
        self._update(repo.id, commit_sha=sha)

        self._update(repo.id, status=RepoStatus.SCANNING, message="Finding source files")
        scan = await asyncio.to_thread(
            scan_repository, dest, max_files=s.max_files, max_file_bytes=s.max_file_bytes
        )
        if not scan.files:
            raise IndexingError("No indexable source files were found in this repository.")
        self._update(repo.id, file_count=len(scan.files), skipped=scan.skipped)

        total_files = len(scan.files)
        self._update(
            repo.id,
            status=RepoStatus.CHUNKING,
            message="Splitting files into searchable pieces",
            processed=0,
            total=total_files,
        )
        chunks: list[Chunk] = []
        batch = max(1, total_files // 50)  # ~50 progress updates
        for i in range(0, total_files, batch):
            files = scan.files[i : i + batch]
            chunks.extend(await asyncio.to_thread(self._chunk_files, files))
            self._update(repo.id, processed=min(i + batch, total_files))
        if not chunks:
            raise IndexingError("The source files produced no searchable content.")

        vectors = await self._embed(repo.id, embedder, chunks)

        self._update(repo.id, message="Saving the index")
        await asyncio.to_thread(self.store.replace, repo.id, chunks, vectors)
        self.retriever.invalidate(repo.id)

        self._update(
            repo.id,
            status=RepoStatus.READY,
            message=f"Indexed {total_files} files into {len(chunks)} searchable pieces",
            chunk_count=len(chunks),
            embedder=embedder.name,
            processed=len(chunks),
            total=len(chunks),
        )

    def _chunk_files(self, files) -> list[Chunk]:
        s = self.settings
        out: list[Chunk] = []
        for f in files:
            out.extend(
                chunk_file(
                    f,
                    max_bytes=s.chunk_max_bytes,
                    window_lines=s.fallback_window_lines,
                    overlap_lines=s.fallback_overlap_lines,
                )
            )
        return out

    def _limiter_for(self, embedder: Embedder) -> SlidingWindowLimiter | None:
        """One limiter per embedding model, shared by all jobs (quotas are per project)."""
        limits = getattr(embedder, "limits", None)
        if limits is None:
            return None
        limiter = self._limiters.get(embedder.name)
        if limiter is None:
            headroom = self.settings.embedding_quota_headroom
            limiter = SlidingWindowLimiter(
                max_tokens=max(1, int(limits.tokens_per_minute * headroom)),
                max_requests=max(1, int(limits.requests_per_minute * headroom)),
                window_s=self.settings.embedding_quota_window_s,
            )
            self._limiters[embedder.name] = limiter
        return limiter

    async def _embed(
        self, repo_id: str, embedder: Embedder, chunks: list[Chunk]
    ) -> list[list[float]]:
        s = self.settings
        hashes = [c.content_hash for c in chunks]
        vectors = await asyncio.to_thread(self.db.cached_vectors, embedder.name, list(set(hashes)))
        unique = {h: c for h, c in zip(hashes, chunks, strict=True)}
        missing = [c for h, c in unique.items() if h not in vectors]
        cached = len(unique) - len(missing)

        limiter = self._limiter_for(embedder)
        # Keep each request to about a third of the per-minute budget so pacing is smooth and
        # progress moves several times a minute.
        per_request = max(1, limiter.max_tokens // 3) if limiter else 10**9
        queue = deque(
            batch_by_tokens(
                missing, Chunk.embed_text, max_tokens=per_request, max_items=s.embedding_batch_size
            )
        )

        total = len(missing)
        message = "Embedding code for search"
        if limiter and total:
            est_tokens = sum(estimate_tokens(c.embed_text()) for c in missing)
            minutes = est_tokens / limiter.max_tokens
            if minutes >= 1:
                message += f" (about {math.ceil(minutes)} min at the embedding API's rate limit)"
        if cached:
            message += f"; {cached} pieces reused from cache"
        self._update(
            repo_id, status=RepoStatus.EMBEDDING, message=message, processed=0, total=total
        )

        done = 0
        failures = 0

        def on_wait(seconds: float) -> None:
            self._update(
                repo_id,
                message=f"Waiting {math.ceil(seconds)}s for the embedding API's per-minute quota"
                f" ({done}/{total} done)",
            )

        while queue:
            batch = queue.popleft()
            texts = [c.embed_text() for c in batch]
            if limiter:
                await limiter.acquire(sum(estimate_tokens(t) for t in texts), on_wait=on_wait)
            try:
                result = await asyncio.to_thread(embedder.embed_documents, texts)
            except RateLimitedError as exc:
                failures += 1
                if failures > s.embedding_max_retries:
                    raise IndexingError(
                        "The embedding provider kept rate-limiting requests. Try again later, or"
                        " set EMBEDDING_PROVIDER=local to embed on this machine."
                    ) from exc
                wait = exc.retry_after or min(60.0, 2.0 * 2 ** (failures - 1))
                # Retry smaller: if our token estimate was off, the halves fit where the whole
                # batch didn't. Resending an over-quota batch unchanged can never succeed.
                if len(batch) > 1:
                    mid = len(batch) // 2
                    queue.appendleft(batch[mid:])
                    queue.appendleft(batch[:mid])
                else:
                    queue.appendleft(batch)
                if limiter:
                    limiter.block_for(wait)  # the next acquire() waits and reports it
                else:
                    on_wait(wait)
                    await asyncio.sleep(wait)
                continue

            failures = 0
            new = {c.content_hash: v for c, v in zip(batch, result, strict=True)}
            vectors.update(new)
            await asyncio.to_thread(self.db.cache_vectors, embedder.name, new)
            done += len(batch)
            self._update(repo_id, processed=done, message=message)
        return [vectors[h] for h in hashes]
