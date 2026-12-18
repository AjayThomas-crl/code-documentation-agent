"""The indexing pipeline: clone -> scan -> chunk -> embed -> store.

Each repo is indexed in a background asyncio task. Blocking work (scanning, parsing, embedding
calls, Chroma writes) runs in worker threads so the API stays responsive, and every stage change
is saved to SQLite and published to SSE subscribers.
"""

import asyncio
import contextlib
import logging
import shutil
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
            message="Splitting files into chunks",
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
            message=f"Indexed {total_files} files into {len(chunks)} chunks",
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

    async def _embed(
        self, repo_id: str, embedder: Embedder, chunks: list[Chunk]
    ) -> list[list[float]]:
        s = self.settings
        hashes = [c.content_hash for c in chunks]
        vectors = await asyncio.to_thread(self.db.cached_vectors, embedder.name, list(set(hashes)))
        missing = [c for c in {h: c for h, c in zip(hashes, chunks, strict=True)}.values()
                   if c.content_hash not in vectors]  # fmt: skip
        cached = len(set(hashes)) - len(missing)

        total = len(missing)
        self._update(
            repo_id,
            status=RepoStatus.EMBEDDING,
            message=f"Embedding chunks ({cached} reused from cache)"
            if cached
            else "Embedding chunks",
            processed=0,
            total=total,
        )
        done = 0
        for i in range(0, total, s.embedding_batch_size):
            batch = missing[i : i + s.embedding_batch_size]
            new = await self._embed_batch(repo_id, embedder, batch, done, total)
            vectors.update(new)
            await asyncio.to_thread(self.db.cache_vectors, embedder.name, new)
            done += len(batch)
            self._update(repo_id, processed=done, message="Embedding chunks")
        return [vectors[h] for h in hashes]

    async def _embed_batch(
        self, repo_id: str, embedder: Embedder, batch: list[Chunk], done: int, total: int
    ) -> dict[str, list[float]]:
        texts = [c.embed_text() for c in batch]
        for attempt in range(self.settings.embedding_max_retries + 1):
            try:
                result = await asyncio.to_thread(embedder.embed_documents, texts)
                return {c.content_hash: v for c, v in zip(batch, result, strict=True)}
            except RateLimitedError as exc:
                if attempt == self.settings.embedding_max_retries:
                    raise IndexingError(
                        "The embedding provider kept rate-limiting requests. Try again later, or"
                        " set EMBEDDING_PROVIDER=local to embed on this machine."
                    ) from exc
                wait = exc.retry_after or min(60.0, 2.0 * 2**attempt)
                self._update(
                    repo_id,
                    message=f"Rate limited by the embedding API, retrying in {int(wait)}s"
                    f" ({done}/{total} done)",
                )
                await asyncio.sleep(wait)
        raise AssertionError("unreachable")
