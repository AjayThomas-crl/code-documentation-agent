import pytest

from app.ingestion.chunker import Chunk, _windows, chunk_file
from app.ingestion.filters import SourceFile
from tests.fakes import AUTH_PY, CLIENT_TS, README_MD


def assert_text_matches_lines(chunks: list[Chunk], source: str) -> None:
    lines = source.splitlines()
    for c in chunks:
        assert 1 <= c.start_line <= c.end_line <= len(lines)
        assert c.text == "\n".join(lines[c.start_line - 1 : c.end_line])


def test_python_is_chunked_on_syntax_with_exact_lines() -> None:
    chunks = chunk_file(SourceFile("src/auth.py", "python", AUTH_PY), max_bytes=300)

    assert len(chunks) > 1
    assert_text_matches_lines(chunks, AUTH_PY)
    issue = next(c for c in chunks if "def issue_token" in c.text)
    assert "issue_token" in issue.symbols or "TokenStore" in issue.scope
    # Every function definition is in some chunk.
    for name in ("issue_token", "revoke_token", "verify_password"):
        assert any(f"def {name}" in c.text for c in chunks)


def test_typescript_is_chunked_with_exact_lines() -> None:
    chunks = chunk_file(SourceFile("src/client.ts", "typescript", CLIENT_TS), max_bytes=200)

    assert chunks
    assert_text_matches_lines(chunks, CLIENT_TS)
    assert any("getJson" in c.text for c in chunks)


def test_docs_use_line_windows() -> None:
    chunks = chunk_file(
        SourceFile("README.md", "markdown", README_MD), window_lines=4, overlap_lines=1
    )

    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 4), (4, 7)]
    assert_text_matches_lines(chunks, README_MD)


def test_unparseable_language_falls_back_to_windows() -> None:
    text = "\n".join(f"line {i}" for i in range(1, 11))
    chunks = chunk_file(
        SourceFile("x.weird", "not-a-real-language", text), window_lines=5, overlap_lines=0
    )

    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 5), (6, 10)]


def test_long_syntax_chunks_are_split() -> None:
    body = "\n".join(f"    x{i} = {i}" for i in range(300))
    source = f"def big():\n{body}\n"
    chunks = chunk_file(
        SourceFile("big.py", "python", source), max_bytes=100_000, window_lines=50, overlap_lines=5
    )

    assert all(c.end_line - c.start_line + 1 <= 50 for c in chunks)
    assert chunks[0].start_line == 1
    assert chunks[-1].end_line == len(source.splitlines())
    assert_text_matches_lines(chunks, source)


def test_empty_and_blank_files_produce_no_chunks() -> None:
    assert chunk_file(SourceFile("a.py", "python", "")) == []
    assert chunk_file(SourceFile("a.md", "markdown", "\n\n  \n")) == []


@pytest.mark.parametrize(
    ("first", "last", "window", "overlap", "expected"),
    [
        (1, 10, 4, 1, [(1, 4), (4, 7), (7, 10)]),
        (1, 3, 10, 2, [(1, 3)]),
        (5, 12, 4, 0, [(5, 8), (9, 12)]),
    ],
)
def test_window_math(first, last, window, overlap, expected) -> None:
    lines = [f"l{i}" for i in range(1, 20)]

    assert [(s, e) for s, e, _ in _windows(lines, first, last, window, overlap)] == expected


def test_window_rejects_bad_overlap() -> None:
    with pytest.raises(ValueError):
        _windows(["a"], 1, 1, 3, 3)


def test_chunk_id_and_embed_text() -> None:
    c = Chunk("src/a.py", "python", 3, 9, "def f():\n    pass", ("f",), ("Outer",))

    assert c.id == "src/a.py:3-9"
    text = c.embed_text()
    assert text.startswith("File: src/a.py\nScope: Outer\nDefines: f\n")
    assert text.endswith("def f():\n    pass")
    assert (
        c.content_hash == Chunk("src/a.py", "python", 3, 9, c.text, ("f",), ("Outer",)).content_hash
    )
