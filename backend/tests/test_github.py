import pytest

from app.ingestion.github import InvalidRepoUrlError, RepoRef, _explain_git_error, parse_github_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/tiangolo/fastapi", RepoRef("tiangolo", "fastapi")),
        ("https://github.com/tiangolo/fastapi/", RepoRef("tiangolo", "fastapi")),
        ("https://github.com/tiangolo/fastapi.git", RepoRef("tiangolo", "fastapi")),
        ("github.com/tiangolo/fastapi", RepoRef("tiangolo", "fastapi")),
        ("  https://www.github.com/a-b/c.d_e  ", RepoRef("a-b", "c.d_e")),
        ("https://github.com/o/r?tab=readme#top", RepoRef("o", "r")),
        ("https://github.com/o/r/tree/main", RepoRef("o", "r", "main")),
        ("https://github.com/o/r/tree/feature/x-1", RepoRef("o", "r", "feature/x-1")),
        ("https://github.com/o/r/tree/v1.2.3", RepoRef("o", "r", "v1.2.3")),
    ],
)
def test_parse_valid_urls(url: str, expected: RepoRef) -> None:
    assert parse_github_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://gitlab.com/o/r",
        "https://github.com.evil.com/o/r",
        "https://github.com/onlyowner",
        "ftp://github.com/o/r",
        "https://user:pass@github.com/o/r",
        "https://github.com:8443/o/r",
        "https://github.com/o/r/blob/main/README.md",
        "https://github.com/-bad/r",
        "https://github.com/o/..",
        "https://github.com/o/r/tree/..%2f..",
        "https://github.com/o/r/tree/-upload-pack",
        "https://github.com/o/r/tree/a..b",
        "https://github.com/o/r/tree",
    ],
)
def test_parse_rejects_unsupported_urls(url: str) -> None:
    with pytest.raises(InvalidRepoUrlError):
        parse_github_url(url)


def test_urls_built_from_ref() -> None:
    ref = RepoRef("o", "r", "dev")

    assert ref.slug == "o/r"
    assert ref.clone_url == "https://github.com/o/r.git"
    assert ref.html_url == "https://github.com/o/r/tree/dev"
    assert ref.blob_url("abc", "src/a.py", 3, 9) == "https://github.com/o/r/blob/abc/src/a.py#L3-L9"
    assert ref.blob_url("abc", "a.py", 4, 4) == "https://github.com/o/r/blob/abc/a.py#L4"
    assert ref.blob_url("abc", "a.py") == "https://github.com/o/r/blob/abc/a.py"


def test_git_errors_are_explained() -> None:
    assert "not found" in _explain_git_error(
        "fatal: could not read Username for 'https://github.com'"
    )
    assert "branch or tag" in _explain_git_error(
        "warning: Could not find remote branch nope to clone.\nfatal: Remote branch nope not found"
    )
