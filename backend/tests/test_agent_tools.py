"""Tools, seen-range tracking and citation verification, against an indexed sample repo."""

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.agent.citations import find_citations, normalize_citations, verify_citations
from app.agent.context import RepoContext, SeenRanges
from app.agent.tools import build_tools
from app.db import RepoRecord, RepoStatus
from app.ingestion.chunker import chunk_file
from app.ingestion.filters import scan_repository
from app.retrieval.embeddings import RateLimitedError
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.store import VectorStore
from tests.fakes import FAKE_SHA, FakeEmbedder

REPO_ID = "r1"


@pytest.fixture
def ctx(tmp_path: Path, sample_repo: Path) -> RepoContext:
    root = tmp_path / "checkout"
    shutil.copytree(sample_repo, root)
    scan = scan_repository(root, max_files=100, max_file_bytes=100_000)
    chunks = [c for f in scan.files for c in chunk_file(f, max_bytes=300)]
    embedder = FakeEmbedder()
    store = VectorStore(tmp_path / "chroma")
    store.replace(REPO_ID, chunks, embedder.embed_documents([c.embed_text() for c in chunks]))
    now = datetime.now(UTC)
    repo = RepoRecord(
        id=REPO_ID, url="https://github.com/acme/sample", owner="acme", name="sample", ref=None,
        commit_sha=FAKE_SHA, status=RepoStatus.READY, embedder=embedder.name,
        created_at=now, updated_at=now,
    )  # fmt: skip
    return RepoContext(repo=repo, root=root, retriever=HybridRetriever(store), embedder=embedder)


def tools_by_name(ctx: RepoContext) -> dict:
    return {t.name: t for t in build_tools(ctx)}


# --- SeenRanges ---------------------------------------------------------------------------


def test_seen_ranges_merge_and_lookup() -> None:
    seen = SeenRanges()
    seen.add("a.py", 10, 20)
    seen.add("a.py", 21, 25)  # adjacent: merges
    seen.add("a.py", 40, 45)
    seen.add("a.py", 5, 1)  # empty range ignored

    assert seen.ranges("a.py") == [(10, 25), (40, 45)]
    assert seen.contains("a.py", 12, 25)
    assert not seen.contains("a.py", 20, 41)
    assert seen.best_overlap("a.py", 20, 42) == (20, 25)
    assert seen.best_overlap("a.py", 30, 35) is None
    assert seen.best_overlap("b.py", 1, 2) is None


# --- Citation parsing and verification -------------------------------------------------------


def test_find_citations_formats() -> None:
    text = (
        "See [src/a.py:L3-L9] and [b.ts:L7], also [c.go:L9-L3] and [d.rs:L4-12]. "
        "Again [src/a.py:L3-L9]. Not citations: [link](x), [a.py:3], [a b.py:L1], [./e.py:L2]"
    )

    assert find_citations(text) == [
        ("[src/a.py:L3-L9]", "src/a.py", 3, 9),
        ("[b.ts:L7]", "b.ts", 7, 7),
        ("[c.go:L9-L3]", "c.go", 3, 9),
        ("[d.rs:L4-12]", "d.rs", 4, 12),
        ("[./e.py:L2]", "e.py", 2, 2),
    ]


def test_verify_citations(ctx: RepoContext) -> None:
    ctx.seen.add("src/auth.py", 21, 22)
    answer = (
        "Passwords are hashed and compared [src/auth.py:L21-L22]. Close: [src/auth.py:L20-L22]. "
        "Unread: [src/auth.py:L1-L3]. Too far: [src/auth.py:L900]. Missing: [nope.py:L1]. "
        "Escape: [../secret.txt:L1]."
    )

    verified, rejected = verify_citations(answer, ctx)

    assert [(c.marker, c.status, c.start_line, c.end_line) for c in verified] == [
        ("[src/auth.py:L21-L22]", "verified", 21, 22),
        ("[src/auth.py:L20-L22]", "adjusted", 21, 22),
    ]
    assert verified[0].snippet[0].startswith("def verify_password")
    assert verified[0].github_url == (
        f"https://github.com/acme/sample/blob/{FAKE_SHA}/src/auth.py#L21-L22"
    )
    assert {r.marker: r.reason for r in rejected} == {
        "[src/auth.py:L1-L3]": "the agent did not read these lines",
        "[src/auth.py:L900]": "lines outside the file",
        "[nope.py:L1]": "file not in repository",
        "[../secret.txt:L1]": "file not in repository",
    }


def test_citation_end_is_clamped_to_file_length(ctx: RepoContext) -> None:
    ctx.seen.add("Makefile", 1, 2)

    verified, rejected = verify_citations("[Makefile:L1-L50]", ctx)

    assert not rejected
    assert (verified[0].start_line, verified[0].end_line) == (1, 2)


# --- Tools ----------------------------------------------------------------------------------


def test_search_code_returns_numbered_code_and_records_it(ctx: RepoContext) -> None:
    out = tools_by_name(ctx)["search_code"].invoke({"query": "verify_password hash"})

    assert "### src/auth.py (lines " in out
    assert "| def verify_password(password, password_hash):" in out
    assert "   21| def verify_password" in out
    assert ctx.seen.contains("src/auth.py", 21, 22)


def test_search_code_falls_back_to_keywords_without_embedder(ctx: RepoContext) -> None:
    ctx.embedder = None

    out = tools_by_name(ctx)["search_code"].invoke({"query": "HttpClient getJson"})

    assert "src/client.ts" in out
    assert "temporarily unavailable" not in out


def test_search_code_survives_rate_limits(ctx: RepoContext) -> None:
    class Limited(FakeEmbedder):
        def embed_query(self, text: str) -> list[float]:
            raise RateLimitedError("slow down")

    ctx.embedder = Limited()

    out = tools_by_name(ctx)["search_code"].invoke({"query": "issue_token"})

    assert out.startswith("(Semantic search is temporarily unavailable")
    assert "issue_token" in out


def test_search_code_no_results(ctx: RepoContext) -> None:
    ctx.embedder = None

    out = tools_by_name(ctx)["search_code"].invoke({"query": "zzqqxx"})

    assert out.startswith("No code matched")
    assert not ctx.seen


def test_read_file_ranges_and_errors(ctx: RepoContext) -> None:
    read = tools_by_name(ctx)["read_file"]

    out = read.invoke({"path": "src/auth.py", "start_line": 6, "end_line": 7})
    assert out.splitlines() == [
        "### src/auth.py (lines 6-7 of 22)",
        "    6| class TokenStore:",
        '    7|     """Keeps issued session tokens in memory."""',
    ]
    assert ctx.seen.ranges("src/auth.py") == [(6, 7)]

    assert "File not found" in read.invoke({"path": "nope.py"})
    assert "Invalid path" in read.invoke({"path": "../../etc/passwd"})
    assert "Invalid path" in read.invoke({"path": ".git/config"})
    assert "only 22 lines" in read.invoke({"path": "src/auth.py", "start_line": 50})


def test_read_file_truncates_long_reads(ctx: RepoContext) -> None:
    (ctx.root / "long.py").write_text("\n".join(f"x{i} = {i}" for i in range(600)))

    out = tools_by_name(ctx)["read_file"].invoke({"path": "long.py"})

    assert "### long.py (lines 1-250 of 600)" in out
    assert "start_line=251" in out
    assert ctx.seen.ranges("long.py") == [(1, 250)]


def test_grep(ctx: RepoContext) -> None:
    grep = tools_by_name(ctx)["grep"]

    out = grep.invoke({"pattern": r"def \w+_token"})
    assert out.splitlines() == [
        "src/auth.py:12: def issue_token(self, user_id):",
        "src/auth.py:17: def revoke_token(self, token):",
    ]
    assert ctx.seen.contains("src/auth.py", 12, 12)
    assert ctx.seen.contains("src/auth.py", 17, 17)

    assert "No lines match" in grep.invoke({"pattern": "TOKENSTORE", "case_sensitive": True})
    assert "src/auth.py:6" in grep.invoke({"pattern": "TOKENSTORE"})
    assert grep.invoke({"pattern": "token", "path_glob": "*.ts"}).startswith("No lines")
    assert "Invalid regular expression" in grep.invoke({"pattern": "("})


def test_list_files(ctx: RepoContext) -> None:
    list_files = tools_by_name(ctx)["list_files"]

    assert list_files.invoke({}).splitlines() == [
        "4 files:", "Makefile", "README.md", "src/auth.py", "src/client.ts",
    ]  # fmt: skip
    assert list_files.invoke({"path_glob": "src"}).splitlines()[1:] == [
        "src/auth.py",
        "src/client.ts",
    ]
    assert list_files.invoke({"path_glob": "*.ts"}).splitlines()[1:] == ["src/client.ts"]
    assert list_files.invoke({"path_glob": "docs/"}) == "No indexed files match."


def test_shorthand_citations_are_expanded() -> None:
    text = "Intro [L1-L2]. See [a/b.tsx:L10-L20], then [L30-L40] and [L50]. Later [c.py:L3] [L4]."

    assert normalize_citations(text) == (
        "Intro [L1-L2]. See [a/b.tsx:L10-L20], then [a/b.tsx:L30-L40] and [a/b.tsx:L50]. "
        "Later [c.py:L3] [c.py:L4]."
    )
