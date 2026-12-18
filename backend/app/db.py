"""SQLite persistence for indexing jobs and the embedding cache.

A fresh connection per operation keeps this safe to call from the event loop and from worker
threads without sharing connections. The volume is tiny (a row per repo), so that's cheap.
"""

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel


class RepoStatus(StrEnum):
    QUEUED = "queued"
    CLONING = "cloning"
    SCANNING = "scanning"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    READY = "ready"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in (RepoStatus.READY, RepoStatus.FAILED)


class RepoRecord(BaseModel):
    id: str
    url: str
    owner: str
    name: str
    ref: str | None
    commit_sha: str | None = None
    status: RepoStatus
    message: str = ""
    processed: int = 0
    total: int = 0
    file_count: int = 0
    chunk_count: int = 0
    skipped: dict[str, int] = {}
    embedder: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime


_SCHEMA = """
CREATE TABLE IF NOT EXISTS repos (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    ref TEXT,
    commit_sha TEXT,
    status TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    processed INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    skipped TEXT NOT NULL DEFAULT '{}',
    embedder TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS repos_slug ON repos (owner, name, ref);
CREATE TABLE IF NOT EXISTS embedding_cache (
    embedder TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    vector BLOB NOT NULL,
    PRIMARY KEY (embedder, content_hash)
);
"""

_UPDATABLE = {
    "commit_sha", "status", "message", "processed", "total", "file_count", "chunk_count",
    "skipped", "embedder", "error",
}  # fmt: skip


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # --- repos ---------------------------------------------------------------

    @staticmethod
    def _to_record(row: sqlite3.Row) -> RepoRecord:
        data = dict(row)
        data["skipped"] = json.loads(data["skipped"] or "{}")
        return RepoRecord.model_validate(data)

    def create_repo(self, *, url: str, owner: str, name: str, ref: str | None) -> RepoRecord:
        now = _now()
        repo_id = uuid.uuid4().hex[:12]
        with self._write_lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO repos (id, url, owner, name, ref, status, message,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (repo_id, url, owner, name, ref, RepoStatus.QUEUED, "Waiting to start", now, now),
            )
        repo = self.get_repo(repo_id)
        assert repo is not None
        return repo

    def get_repo(self, repo_id: str) -> RepoRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM repos WHERE id = ?", (repo_id,)).fetchone()
        return self._to_record(row) if row else None

    def find_repo(self, owner: str, name: str, ref: str | None) -> RepoRecord | None:
        """Most recent record for owner/name@ref. GitHub names are case-insensitive."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM repos WHERE lower(owner) = lower(?) AND lower(name) = lower(?)"
                " AND ref IS ? ORDER BY created_at DESC LIMIT 1",
                (owner, name, ref),
            ).fetchone()
        return self._to_record(row) if row else None

    def list_repos(self) -> list[RepoRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM repos ORDER BY created_at DESC").fetchall()
        return [self._to_record(r) for r in rows]

    def update_repo(self, repo_id: str, **fields: Any) -> RepoRecord:
        unknown = set(fields) - _UPDATABLE
        if unknown:
            raise ValueError(f"cannot update {sorted(unknown)}")
        if "skipped" in fields:
            fields["skipped"] = json.dumps(dict(fields["skipped"]))
        if "status" in fields:
            fields["status"] = str(fields["status"])
        assignments = ", ".join(f"{k} = ?" for k in fields)
        with self._write_lock, self._connect() as conn:
            conn.execute(
                f"UPDATE repos SET {assignments}, updated_at = ? WHERE id = ?",
                (*fields.values(), _now(), repo_id),
            )
        repo = self.get_repo(repo_id)
        if repo is None:
            raise KeyError(repo_id)
        return repo

    def delete_repo(self, repo_id: str) -> None:
        with self._write_lock, self._connect() as conn:
            conn.execute("DELETE FROM repos WHERE id = ?", (repo_id,))

    def fail_interrupted_jobs(self) -> int:
        """Mark jobs left mid-way by a server restart as failed. Returns how many there were."""
        active = [s.value for s in RepoStatus if not s.is_terminal]
        marks = ",".join("?" * len(active))
        with self._write_lock, self._connect() as conn:
            cur = conn.execute(
                f"UPDATE repos SET status = ?, error = ?, message = ?, updated_at = ?"
                f" WHERE status IN ({marks})",
                (
                    RepoStatus.FAILED,
                    "Indexing was interrupted by a server restart. Submit the URL again.",
                    "Interrupted",
                    _now(),
                    *active,
                ),
            )
            return cur.rowcount

    # --- embedding cache -----------------------------------------------------

    def cached_vectors(self, embedder: str, hashes: list[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        with self._connect() as conn:
            for i in range(0, len(hashes), 500):
                batch = hashes[i : i + 500]
                rows = conn.execute(
                    f"SELECT content_hash, vector FROM embedding_cache WHERE embedder = ?"
                    f" AND content_hash IN ({','.join('?' * len(batch))})",
                    (embedder, *batch),
                ).fetchall()
                for row in rows:
                    found[row["content_hash"]] = np.frombuffer(
                        row["vector"], dtype=np.float32
                    ).tolist()
        return found

    def cache_vectors(self, embedder: str, items: dict[str, list[float]]) -> None:
        with self._write_lock, self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO embedding_cache (embedder, content_hash, vector)"
                " VALUES (?, ?, ?)",
                [
                    (embedder, h, np.asarray(v, dtype=np.float32).tobytes())
                    for h, v in items.items()
                ],
            )
