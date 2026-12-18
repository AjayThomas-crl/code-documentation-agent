"""Decide which files in a clone are worth indexing."""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from tree_sitter_language_pack import detect_language_from_path

SKIP_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", "node_modules", "bower_components", "vendor", "dist", "build",
        "out", "target", ".next", ".nuxt", ".svelte-kit", "__pycache__", ".venv", "venv", "env",
        ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "coverage", "htmlcov", ".idea",
        ".vscode", ".gradle", ".terraform", "Pods", "DerivedData",
    }
)  # fmt: skip

SKIP_FILENAMES = frozenset(
    {
        "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "poetry.lock", "uv.lock",
        "Pipfile.lock", "Cargo.lock", "Gemfile.lock", "composer.lock", "go.sum", "mix.lock",
        "flake.lock", "packages.lock.json", ".DS_Store",
    }
)  # fmt: skip

SKIP_SUFFIXES = (
    ".min.js", ".min.css", ".map", ".lock", ".log",
    # images, media, fonts
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svg", ".avif", ".tif", ".tiff",
    ".mp3", ".mp4", ".wav", ".ogg", ".webm", ".mov", ".avi", ".woff", ".woff2", ".ttf", ".otf",
    ".eot",
    # archives, binaries, documents, data dumps
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".war", ".whl", ".egg",
    ".exe", ".dll", ".so", ".dylib", ".a", ".o", ".obj", ".class", ".pyc", ".pyo", ".wasm",
    ".bin", ".dat", ".db", ".sqlite", ".sqlite3", ".parquet", ".pkl", ".npy", ".npz", ".h5",
    ".onnx", ".pt", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".ipynb",
)  # fmt: skip

# Files with no extension that are still useful to index.
KNOWN_FILENAMES = {
    "Dockerfile": "dockerfile",
    "Makefile": "make",
    "Justfile": "just",
    "Procfile": "text",
    "Gemfile": "ruby",
    "Rakefile": "ruby",
    "LICENSE": "text",
}

DOC_LANGUAGES = frozenset({"markdown", "rst", "text", "asciidoc", "org"})

# A line longer than this almost always means minified or generated output.
_MAX_LINE_CHARS = 2000


@dataclass(frozen=True)
class SourceFile:
    path: str  # repo-relative POSIX path
    language: str
    text: str

    @property
    def is_doc(self) -> bool:
        return self.language in DOC_LANGUAGES


@dataclass
class ScanResult:
    files: list[SourceFile] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)


def language_for(path: str) -> str:
    name = PurePosixPath(path).name
    if name in KNOWN_FILENAMES:
        return KNOWN_FILENAMES[name]
    return detect_language_from_path(path) or "text"


def skip_reason_for_path(rel: PurePosixPath) -> str | None:
    if any(part in SKIP_DIRS for part in rel.parts[:-1]):
        return "ignored_dir"
    name = rel.name
    if name in SKIP_FILENAMES:
        return "lockfile"
    if name.lower().endswith(SKIP_SUFFIXES):
        return "binary_or_generated"
    return None


def read_text(path: Path, max_bytes: int) -> tuple[str | None, str | None]:
    """Return (text, None) for an indexable text file, or (None, reason) to skip it."""
    try:
        size = path.stat().st_size
    except OSError:
        return None, "unreadable"
    if size == 0:
        return None, "empty"
    if size > max_bytes:
        return None, "too_large"
    try:
        raw = path.read_bytes()
    except OSError:
        return None, "unreadable"
    if b"\x00" in raw[:8192]:
        return None, "binary"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "binary"
    if not text.strip():
        return None, "empty"
    if max((len(line) for line in text.splitlines()), default=0) > _MAX_LINE_CHARS:
        return None, "minified"
    return text, None


def _walk(root: Path) -> Iterator[Path]:
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.is_symlink():
            continue
        if entry.is_dir():
            if entry.name in SKIP_DIRS:
                continue
            yield from _walk(entry)
        elif entry.is_file():
            yield entry


def scan_repository(root: Path, *, max_files: int, max_file_bytes: int) -> ScanResult:
    """Collect indexable text files under `root`.

    When there are more than `max_files`, code is kept ahead of docs and shallower files ahead of
    deeper ones; the rest are counted as skipped with reason "over_file_limit".
    """
    result = ScanResult()
    candidates: list[SourceFile] = []
    for abs_path in _walk(root):
        rel = PurePosixPath(abs_path.relative_to(root).as_posix())
        reason = skip_reason_for_path(rel)
        if reason is None:
            text, reason = read_text(abs_path, max_file_bytes)
        if reason is not None:
            result.skipped[reason] += 1
            continue
        assert text is not None
        candidates.append(SourceFile(path=str(rel), language=language_for(str(rel)), text=text))

    candidates.sort(key=lambda f: (f.is_doc, f.path.count("/"), f.path))
    result.files = candidates[:max_files]
    if len(candidates) > max_files:
        result.skipped["over_file_limit"] += len(candidates) - max_files
    return result
