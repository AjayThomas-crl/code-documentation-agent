import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.ingestion.github import CloneError, RepoRef
from app.main import create_app
from app.retrieval.embeddings import QuotaLimits, RateLimitedError
from tests.fakes import FAKE_SHA, FakeEmbedder, make_local_cloner

URL = "https://github.com/acme/sample"


def read_progress(client: TestClient, repo_id: str) -> list[dict]:
    """Collect `progress` SSE events until the job reaches a terminal state."""
    events: list[dict] = []
    with client.stream("GET", f"/api/repos/{repo_id}/events") as res:
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        event_name = None
        for line in res.iter_lines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and event_name == "progress":
                events.append(json.loads(line.split(":", 1)[1]))
                if events[-1]["status"] in ("ready", "failed"):
                    break
    return events


def wait_for_terminal(client: TestClient, repo_id: str, timeout: float = 20) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"/api/repos/{repo_id}").json()
        if body["status"] in ("ready", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError("indexing did not finish")


@contextmanager
def make_client(settings: Settings, embedder, cloner) -> Iterator[TestClient]:
    app = create_app(settings, embedder_factory=lambda: embedder, cloner=cloner)
    with TestClient(app) as c:
        yield c


def test_index_repo_end_to_end(client: TestClient) -> None:
    res = client.post("/api/repos", json={"url": URL})
    assert res.status_code == 202
    repo = res.json()
    assert repo["owner"] == "acme" and repo["name"] == "sample"
    assert repo["status"] == "queued"

    events = read_progress(client, repo["id"])
    statuses = [e["status"] for e in events]
    assert statuses[-1] == "ready", events[-1]
    # Stages are reported in order (a late subscriber may miss early ones, never reorder them).
    order = ["queued", "cloning", "scanning", "chunking", "embedding", "ready"]
    seen = [s for s in order if s in statuses]
    assert seen == sorted(seen, key=order.index)

    final = client.get(f"/api/repos/{repo['id']}").json()
    assert final["commit_sha"] == FAKE_SHA
    assert final["file_count"] == 4
    assert final["chunk_count"] >= 4
    assert final["skipped"]["lockfile"] == 1
    assert final["error"] is None
    assert "embedder" not in final


def test_resubmitting_returns_existing_repo(client: TestClient) -> None:
    first = client.post("/api/repos", json={"url": URL}).json()
    wait_for_terminal(client, first["id"])

    again = client.post("/api/repos", json={"url": "github.com/ACME/sample.git"})

    assert again.status_code == 200
    assert again.json()["id"] == first["id"]
    assert len(client.get("/api/repos").json()) == 1


def test_invalid_url_is_rejected(client: TestClient) -> None:
    res = client.post("/api/repos", json={"url": "https://gitlab.com/a/b"})

    assert res.status_code == 422
    assert "github.com" in res.json()["detail"]


def test_events_for_finished_repo_close_immediately(client: TestClient) -> None:
    repo = client.post("/api/repos", json={"url": URL}).json()
    wait_for_terminal(client, repo["id"])

    events = read_progress(client, repo["id"])

    assert [e["status"] for e in events] == ["ready"]


def test_unknown_repo_is_404(client: TestClient) -> None:
    assert client.get("/api/repos/nope").status_code == 404
    assert client.get("/api/repos/nope/events").status_code == 404
    assert client.get("/api/repos/nope/file", params={"path": "a.py"}).status_code == 404
    assert client.delete("/api/repos/nope").status_code == 404


def test_file_snippet(client: TestClient) -> None:
    repo = client.post("/api/repos", json={"url": URL}).json()
    wait_for_terminal(client, repo["id"])

    res = client.get(
        f"/api/repos/{repo['id']}/file", params={"path": "src/auth.py", "start": 6, "end": 7}
    )

    assert res.status_code == 200
    body = res.json()
    assert body["lines"] == [
        "class TokenStore:",
        '    """Keeps issued session tokens in memory."""',
    ]
    assert body["start_line"] == 6 and body["end_line"] == 7
    assert body["language"] == "python"
    assert body["github_url"] == f"https://github.com/acme/sample/blob/{FAKE_SHA}/src/auth.py#L6-L7"


def test_file_snippet_clamps_end_and_rejects_bad_ranges(client: TestClient) -> None:
    repo = client.post("/api/repos", json={"url": URL}).json()
    wait_for_terminal(client, repo["id"])
    base = f"/api/repos/{repo['id']}/file"

    whole = client.get(base, params={"path": "Makefile", "end": 999}).json()
    assert whole["end_line"] == whole["total_lines"] == 2
    assert client.get(base, params={"path": "Makefile", "start": 50}).status_code == 416
    assert client.get(base, params={"path": "Makefile", "start": 2, "end": 1}).status_code == 400
    assert client.get(base, params={"path": "nope.py"}).status_code == 404


def test_file_snippet_blocks_path_traversal(client: TestClient, tmp_path: Path) -> None:
    repo = client.post("/api/repos", json={"url": URL}).json()
    wait_for_terminal(client, repo["id"])
    base = f"/api/repos/{repo['id']}/file"

    for bad in ("../../app.db", "/etc/passwd", "src/../../x", ".git/config", "src/\x00.py"):
        res = client.get(base, params={"path": bad})
        assert res.status_code == 400, bad


def test_delete_removes_everything(client: TestClient, settings: Settings) -> None:
    repo = client.post("/api/repos", json={"url": URL}).json()
    wait_for_terminal(client, repo["id"])
    checkout = settings.data_dir / "repos" / repo["id"]
    assert checkout.is_dir()

    assert client.delete(f"/api/repos/{repo['id']}").status_code == 204

    assert client.get(f"/api/repos/{repo['id']}").status_code == 404
    assert not checkout.exists()


def test_clone_failure_is_reported_and_can_be_retried(
    settings: Settings, sample_repo: Path
) -> None:
    attempts = {"n": 0}
    good = make_local_cloner(sample_repo)

    async def flaky(repo: RepoRef, dest: Path, timeout_s: float) -> str:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise CloneError("Repository not found. Check the URL and make sure it is public.")
        return await good(repo, dest, timeout_s)

    with make_client(settings, FakeEmbedder(), flaky) as client:
        repo = client.post("/api/repos", json={"url": URL}).json()
        failed = wait_for_terminal(client, repo["id"])
        assert failed["status"] == "failed"
        assert "Repository not found" in failed["error"]

        retry = client.post("/api/repos", json={"url": URL})
        assert retry.status_code == 202
        assert retry.json()["id"] == repo["id"]
        assert wait_for_terminal(client, repo["id"])["status"] == "ready"


class RateLimitedOnce(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not self.failed:
            self.failed = True
            raise RateLimitedError("slow down", retry_after=0.01)
        return super().embed_documents(texts)


def test_rate_limits_are_retried(settings: Settings, sample_repo: Path) -> None:
    embedder = RateLimitedOnce()
    with make_client(settings, embedder, make_local_cloner(sample_repo)) as client:
        repo = client.post("/api/repos", json={"url": URL}).json()

        assert wait_for_terminal(client, repo["id"])["status"] == "ready"
    assert embedder.failed


class AlwaysRateLimited(FakeEmbedder):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RateLimitedError("slow down", retry_after=0.001)


def test_persistent_rate_limits_fail_with_advice(settings: Settings, sample_repo: Path) -> None:
    settings = settings.model_copy(update={"embedding_max_retries": 2})
    with make_client(settings, AlwaysRateLimited(), make_local_cloner(sample_repo)) as client:
        repo = client.post("/api/repos", json={"url": URL}).json()
        final = wait_for_terminal(client, repo["id"])

    assert final["status"] == "failed"
    assert "EMBEDDING_PROVIDER=local" in final["error"]


def test_reindexing_reuses_cached_embeddings(settings: Settings, sample_repo: Path) -> None:
    embedder = FakeEmbedder()
    with make_client(settings, embedder, make_local_cloner(sample_repo)) as client:
        first = client.post("/api/repos", json={"url": URL}).json()
        wait_for_terminal(client, first["id"])
        calls_after_first = embedder.document_calls

        second = client.post("/api/repos", json={"url": URL + "/tree/main"}).json()
        assert wait_for_terminal(client, second["id"])["status"] == "ready"

    assert calls_after_first > 0
    assert embedder.document_calls == calls_after_first  # same content, nothing re-embedded


def test_missing_gemini_key_fails_fast(settings: Settings, sample_repo: Path) -> None:
    app = create_app(settings, cloner=make_local_cloner(sample_repo))  # real embedder factory
    with TestClient(app) as client:
        repo = client.post("/api/repos", json={"url": URL}).json()
        final = wait_for_terminal(client, repo["id"])

    assert final["status"] == "failed"
    assert "GEMINI_API_KEY" in final["error"]
    assert final["commit_sha"] is None  # never got as far as cloning


class QuotaEnforcingEmbedder(FakeEmbedder):
    """Behaves like Gemini's free tier: 429 when a window's token budget would be exceeded."""

    def __init__(self, tokens_per_window: int, window_s: float, max_texts: int | None = None):
        super().__init__()
        self.limits = QuotaLimits(tokens_per_minute=tokens_per_window, requests_per_minute=1000)
        self._budget = tokens_per_window
        self._window_s = window_s
        self._max_texts = max_texts
        self._sent: list[tuple[float, int]] = []
        self.rejections = 0
        self.batch_sizes: list[int] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        now = time.monotonic()
        self._sent = [(t, n) for t, n in self._sent if t > now - self._window_s]
        cost = sum(len(t) // 3 for t in texts)  # the "real" tokenizer
        too_many = self._max_texts is not None and len(texts) > self._max_texts
        if too_many or sum(n for _, n in self._sent) + cost > self._budget:
            self.rejections += 1
            raise RateLimitedError("quota", retry_after=0.05)
        self._sent.append((now, cost))
        self.batch_sizes.append(len(texts))
        return super().embed_documents(texts)


def test_embedding_is_paced_under_the_quota(settings: Settings, sample_repo: Path) -> None:
    # A budget so small that the sample repo needs several windows' worth of quota.
    settings = settings.model_copy(
        update={"embedding_quota_window_s": 0.3, "embedding_quota_headroom": 0.9}
    )
    embedder = QuotaEnforcingEmbedder(tokens_per_window=400, window_s=0.3)
    with make_client(settings, embedder, make_local_cloner(sample_repo)) as client:
        repo = client.post("/api/repos", json={"url": URL}).json()
        final = wait_for_terminal(client, repo["id"], timeout=30)

    assert final["status"] == "ready", final["error"]
    assert embedder.rejections == 0  # pacing kept every request under the quota
    assert len(embedder.batch_sizes) > 1


def test_rejected_batches_are_split_and_retried(settings: Settings, sample_repo: Path) -> None:
    # The provider rejects any request with more than 2 texts, whatever our estimate says.
    embedder = QuotaEnforcingEmbedder(tokens_per_window=10**9, window_s=1, max_texts=2)
    with make_client(settings, embedder, make_local_cloner(sample_repo)) as client:
        repo = client.post("/api/repos", json={"url": URL}).json()
        final = wait_for_terminal(client, repo["id"], timeout=30)

    assert final["status"] == "ready", final["error"]
    assert embedder.rejections >= 1
    assert max(embedder.batch_sizes) <= 2
