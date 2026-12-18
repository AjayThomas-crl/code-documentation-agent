"""In-process pub/sub so SSE clients see indexing progress as it happens."""

import asyncio
from collections import defaultdict

from app.db import RepoRecord


class ProgressBroker:
    """Fans out repo snapshots to every subscriber of that repo.

    Must be used from the event loop thread. Each subscriber gets its own bounded queue; if a slow
    client falls behind, its oldest unread snapshot is dropped (only the latest state matters).
    """

    def __init__(self, maxsize: int = 32) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[RepoRecord]]] = defaultdict(set)
        self._maxsize = maxsize

    def subscribe(self, repo_id: str) -> asyncio.Queue[RepoRecord]:
        queue: asyncio.Queue[RepoRecord] = asyncio.Queue(maxsize=self._maxsize)
        self._subscribers[repo_id].add(queue)
        return queue

    def unsubscribe(self, repo_id: str, queue: asyncio.Queue[RepoRecord]) -> None:
        subs = self._subscribers.get(repo_id)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                del self._subscribers[repo_id]

    def publish(self, record: RepoRecord) -> None:
        for queue in list(self._subscribers.get(record.id, ())):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(record)

    def subscriber_count(self, repo_id: str) -> int:
        return len(self._subscribers.get(repo_id, ()))
