"""Safe, read-only access to files inside an indexed checkout."""

from pathlib import Path


def resolve_repo_path(root: Path, rel_path: str) -> Path:
    """Resolve a repo-relative path, refusing anything that escapes the repository root."""
    if not rel_path or "\x00" in rel_path or rel_path.startswith(("/", "\\")):
        raise ValueError("invalid path")
    root = root.resolve()
    candidate = (root / rel_path).resolve()
    if not candidate.is_relative_to(root) or candidate == root:
        raise ValueError("path escapes the repository")
    if any(part == ".git" for part in candidate.relative_to(root).parts):
        raise ValueError("invalid path")
    return candidate


def read_lines(root: Path, rel_path: str) -> list[str]:
    """All lines of a repo file. Raises ValueError for bad paths, FileNotFoundError if missing."""
    path = resolve_repo_path(root, rel_path)
    if not path.is_file():
        raise FileNotFoundError(rel_path)
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def number_lines(lines: list[str], first_line: int) -> str:
    """Render lines with their 1-based line numbers, e.g. '   42| return x'."""
    return "\n".join(f"{first_line + i:>5}| {line}" for i, line in enumerate(lines))
