"""Chroma-backed vector store, one collection per indexed repository."""

from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.ingestion.chunker import Chunk

_ADD_BATCH = 1000


def _collection_name(repo_id: str) -> str:
    return f"repo_{repo_id}"


def _metadata(chunk: Chunk) -> dict[str, str | int]:
    return {
        "path": chunk.path,
        "language": chunk.language,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "symbols": "\x1f".join(chunk.symbols),
        "scope": "\x1f".join(chunk.scope),
    }


def _chunk_from(document: str, meta: dict) -> Chunk:
    def split(value: object) -> tuple[str, ...]:
        return tuple(s for s in str(value or "").split("\x1f") if s)

    return Chunk(
        path=str(meta["path"]),
        language=str(meta["language"]),
        start_line=int(meta["start_line"]),
        end_line=int(meta["end_line"]),
        text=document,
        symbols=split(meta.get("symbols")),
        scope=split(meta.get("scope")),
    )


class VectorStore:
    def __init__(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )

    def replace(self, repo_id: str, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Store `chunks` for a repo, replacing anything indexed for it before."""
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        self.delete(repo_id)
        collection = self._client.create_collection(
            name=_collection_name(repo_id),
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
        )
        for i in range(0, len(chunks), _ADD_BATCH):
            batch = chunks[i : i + _ADD_BATCH]
            collection.add(
                ids=[c.id for c in batch],
                documents=[c.text for c in batch],
                metadatas=[_metadata(c) for c in batch],
                embeddings=vectors[i : i + _ADD_BATCH],
            )

    def query(self, repo_id: str, vector: list[float], k: int) -> list[tuple[str, float]]:
        """Return up to k (chunk_id, cosine similarity) pairs, best first."""
        collection = self._client.get_collection(_collection_name(repo_id), embedding_function=None)
        count = collection.count()
        if count == 0:
            return []
        res = collection.query(
            query_embeddings=[vector], n_results=min(k, count), include=["distances"]
        )
        ids = res["ids"][0]
        distances = (res.get("distances") or [[]])[0]
        return [(i, 1.0 - float(d)) for i, d in zip(ids, distances, strict=True)]

    def all_chunks(self, repo_id: str) -> list[Chunk]:
        collection = self._client.get_collection(_collection_name(repo_id), embedding_function=None)
        res = collection.get(include=["documents", "metadatas"])
        docs = res.get("documents") or []
        metas = res.get("metadatas") or []
        return [_chunk_from(d, dict(m)) for d, m in zip(docs, metas, strict=True)]

    def count(self, repo_id: str) -> int:
        try:
            return self._client.get_collection(_collection_name(repo_id)).count()
        except Exception:
            return 0

    def delete(self, repo_id: str) -> None:
        name = _collection_name(repo_id)
        if name in {c.name for c in self._client.list_collections()}:
            self._client.delete_collection(name)
