from pathlib import Path

from app.ingestion.filters import language_for, scan_repository


def test_scan_keeps_source_and_skips_junk(sample_repo: Path) -> None:
    result = scan_repository(sample_repo, max_files=100, max_file_bytes=100_000)

    paths = [f.path for f in result.files]
    assert sorted(paths) == ["Makefile", "README.md", "src/auth.py", "src/client.ts"]
    assert result.skipped["lockfile"] == 1
    assert result.skipped["binary_or_generated"] == 1  # logo.png
    assert result.skipped["binary"] == 1  # blob.raw
    assert result.skipped["minified"] == 1  # bundle.js
    assert result.skipped["empty"] == 1  # empty.py
    # node_modules and .git are never walked, so their files aren't even counted.
    assert not any("node_modules" in p or ".git" in p for p in paths)


def test_scan_skips_files_over_size_limit(sample_repo: Path) -> None:
    result = scan_repository(sample_repo, max_files=100, max_file_bytes=200)

    assert "src/auth.py" not in [f.path for f in result.files]
    assert result.skipped["too_large"] >= 1


def test_file_limit_prefers_code_over_docs(sample_repo: Path) -> None:
    result = scan_repository(sample_repo, max_files=2, max_file_bytes=100_000)

    assert [f.path for f in result.files] == ["Makefile", "src/auth.py"]
    assert result.skipped["over_file_limit"] == 2


def test_symlinks_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("top secret\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "main.py").write_text("print('hi')\n")
    (repo / "leak.txt").symlink_to(outside)

    result = scan_repository(repo, max_files=10, max_file_bytes=10_000)

    assert [f.path for f in result.files] == ["main.py"]


def test_language_detection() -> None:
    assert language_for("src/app.py") == "python"
    assert language_for("web/App.tsx") == "tsx"
    assert language_for("docs/guide.md") == "markdown"
    assert language_for("Dockerfile") == "dockerfile"
    assert language_for("notes.unknownext") == "text"
