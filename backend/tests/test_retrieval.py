from pathlib import Path

import pytest

from app.ingestion.chunker import Chunk
from app.retrieval.embeddings import normalize
from app.retrieval.hybrid import HybridRetriever, reciprocal_rank_fusion
from app.retrieval.keyword import KeywordIndex, tokenize
from app.retrieval.store import VectorStore
from tests.fakes import FakeEmbedder

CHUNKS = [
    Chunk(
        "src/auth.py", "python", 1, 10,
        "def issue_token(user_id):\n    return sign(user_id)", ("issue_token",),
    ),
    Chunk(
        "src/auth.py", "python", 12, 20,
        "def verify_password(pw, hashed):\n    return check(pw, hashed)", ("verify_password",),
    ),
    Chunk(
        "src/http.ts", "typescript", 1, 15,
        "export class HttpClient {\n  getJson(path) {}\n}", ("HttpClient",), ("HttpClient",),
    ),
    Chunk("README.md", "markdown", 1, 5, "# Project\nHow to install and run the server."),
]  # fmt: skip


def test_tokenize_splits_identifiers() -> None:
    assert tokenize("getUserName") == ["getusername", "get", "user", "name"]
    assert tokenize("parse_config(x)") == ["parse_config", "parse", "config", "x"]
    assert tokenize("HTTPServer v2") == ["httpserver", "http", "server", "v2"]


def test_keyword_index_finds_identifiers() -> None:
    index = KeywordIndex(CHUNKS)

    hits = index.search("where is verify_password defined?", k=3)

    assert hits[0][0] == "src/auth.py:12-20"


def test_keyword_index_matches_identifier_parts() -> None:
    index = KeywordIndex(CHUNKS)

    assert index.search("http client", k=1)[0][0] == "src/http.ts:1-15"


def test_keyword_index_empty_cases() -> None:
    assert KeywordIndex([]).search("anything", 5) == []
    assert KeywordIndex(CHUNKS).search("!!!", 5) == []


def test_rrf_rewards_agreement_between_rankings() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "d"]], k=60)

    assert [cid for cid, _ in fused] == ["b", "a", "d", "c"]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_normalize() -> None:
    assert normalize([3.0, 4.0]) == [0.6, 0.8]
    assert normalize([0.0, 0.0]) == [0.0, 0.0]


@pytest.fixture
def store(tmp_path: Path) -> VectorStore:
    return VectorStore(tmp_path / "chroma")


def test_vector_store_round_trip(store: VectorStore) -> None:
    emb = FakeEmbedder()
    store.replace("r1", CHUNKS, emb.embed_documents([c.embed_text() for c in CHUNKS]))

    assert store.count("r1") == 4
    assert sorted(c.id for c in store.all_chunks("r1")) == sorted(c.id for c in CHUNKS)
    restored = next(c for c in store.all_chunks("r1") if c.path == "src/http.ts")
    assert restored == CHUNKS[2]

    top_id, similarity = store.query("r1", emb.embed_query("HttpClient getJson"), k=2)[0]
    assert top_id == "src/http.ts:1-15"
    assert 0 < similarity <= 1.0001


def test_vector_store_replace_and_delete(store: VectorStore) -> None:
    emb = FakeEmbedder()
    store.replace("r1", CHUNKS, emb.embed_documents([c.text for c in CHUNKS]))
    store.replace("r1", CHUNKS[:1], emb.embed_documents([CHUNKS[0].text]))

    assert store.count("r1") == 1
    store.delete("r1")
    assert store.count("r1") == 0
    store.delete("r1")  # deleting twice is fine


def test_vector_store_rejects_mismatched_lengths(store: VectorStore) -> None:
    with pytest.raises(ValueError):
        store.replace("r1", CHUNKS, [[1.0]])


def test_hybrid_search_combines_both_signals(store: VectorStore) -> None:
    emb = FakeEmbedder()
    store.replace("r1", CHUNKS, emb.embed_documents([c.embed_text() for c in CHUNKS]))
    retriever = HybridRetriever(store)

    hits = retriever.search("r1", "how does verify_password check the hash", emb, k=2)

    assert hits[0].chunk.id == "src/auth.py:12-20"
    assert hits[0].dense_rank is not None and hits[0].keyword_rank == 1
    assert len(hits) == 2


def test_hybrid_index_is_rebuilt_after_invalidate(store: VectorStore) -> None:
    emb = FakeEmbedder()
    retriever = HybridRetriever(store)
    store.replace("r1", CHUNKS[:1], emb.embed_documents([CHUNKS[0].text]))
    assert [h.chunk.id for h in retriever.search("r1", "HttpClient", emb)] != ["src/http.ts:1-15"]

    store.replace("r1", CHUNKS, emb.embed_documents([c.text for c in CHUNKS]))
    retriever.invalidate("r1")

    assert retriever.search("r1", "HttpClient", emb)[0].chunk.id == "src/http.ts:1-15"
