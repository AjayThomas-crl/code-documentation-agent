"""The agent's tools. All of them are read-only views of the indexed checkout.

Every tool shows code with line numbers and records what it showed in `ctx.seen`, so citations
can be checked against what the agent actually read.
"""

import fnmatch
import re

from langchain_core.tools import BaseTool, tool

from app.agent.context import RepoContext
from app.repo_files import number_lines, read_lines
from app.retrieval.embeddings import EmbeddingError, RateLimitedError

MAX_READ_LINES = 250
MAX_GREP_RESULTS = 60
MAX_LIST_RESULTS = 300
MAX_PATTERN_CHARS = 200


def build_tools(ctx: RepoContext) -> list[BaseTool]:
    repo_id = ctx.repo.id

    @tool
    def search_code(query: str, max_results: int = 6) -> str:
        """Search the repository for code relevant to a question.

        Combines semantic search with keyword search over identifiers, so both "how are users
        authenticated" and "verify_password" work. Returns matching code with line numbers.
        Use read_file to see more context around a result.
        """
        k = max(1, min(max_results, 10))
        note = ""
        hits = []
        if ctx.embedder is not None:
            try:
                hits = ctx.retriever.search(repo_id, query, ctx.embedder, k=k)
            except (RateLimitedError, EmbeddingError):
                note = "(Semantic search is temporarily unavailable; showing keyword matches.)\n\n"
        if not hits:
            hits = ctx.retriever.keyword_search(repo_id, query, k=k)
        if not hits:
            return note + f"No code matched {query!r}. Try other words, grep, or list_files."

        parts = []
        for h in hits:
            c = h.chunk
            ctx.seen.add(c.path, c.start_line, c.end_line)
            where = f" — in {' > '.join(c.scope)}" if c.scope else ""
            body = number_lines(c.text.splitlines(), c.start_line)
            parts.append(f"### {c.path} (lines {c.start_line}-{c.end_line}){where}\n{body}")
        return note + "\n\n".join(parts)

    @tool
    def read_file(path: str, start_line: int = 1, end_line: int | None = None) -> str:
        """Read lines from a file in the repository (1-based, inclusive), with line numbers.

        Reads at most 250 lines per call; call again with a later start_line to continue.
        """
        try:
            lines = read_lines(ctx.root, path)
        except ValueError:
            return f"Invalid path: {path!r}. Paths are relative to the repository root."
        except FileNotFoundError:
            return f"File not found: {path!r}. Use list_files to see available paths."
        total = len(lines)
        if total == 0:
            return f"{path} is empty."
        start = max(1, start_line)
        if start > total:
            return f"{path} has only {total} lines."
        end = min(end_line or total, total, start + MAX_READ_LINES - 1)
        if end < start:
            return "end_line must be greater than or equal to start_line."

        ctx.seen.add(path, start, end)
        header = f"### {path} (lines {start}-{end} of {total})"
        footer = ""
        if end < (end_line or total) and end < total:
            footer = f"\n(Truncated. Call read_file with start_line={end + 1} to continue.)"
        return f"{header}\n{number_lines(lines[start - 1 : end], start)}{footer}"

    @tool
    def grep(pattern: str, path_glob: str | None = None, case_sensitive: bool = False) -> str:
        """Find lines matching a regular expression across the repository's indexed files.

        Optionally restrict to files matching path_glob (e.g. "src/**/*.py" or "*.ts").
        Returns up to 60 matches as path:line: text.
        """
        if len(pattern) > MAX_PATTERN_CHARS:
            return "Pattern is too long."
        try:
            regex = re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)
        except re.error as exc:
            return f"Invalid regular expression: {exc}"

        matches: list[str] = []
        for path in ctx.retriever.indexed_paths(repo_id):
            if path_glob and not _glob_match(path, path_glob):
                continue
            try:
                lines = read_lines(ctx.root, path)
            except (ValueError, FileNotFoundError):
                continue
            for i, line in enumerate(lines, start=1):
                if regex.search(line):
                    ctx.seen.add(path, i, i)
                    matches.append(f"{path}:{i}: {line.strip()[:200]}")
                    if len(matches) >= MAX_GREP_RESULTS:
                        return "\n".join(matches) + "\n(More matches not shown; narrow the search.)"
        return "\n".join(matches) if matches else f"No lines match {pattern!r}."

    @tool
    def list_files(path_glob: str = "") -> str:
        """List indexed files, optionally filtered by a directory prefix or glob (e.g. "src/" or
        "**/*.go"). Use it to understand the repository layout."""
        paths = ctx.retriever.indexed_paths(repo_id)
        if path_glob:
            if any(ch in path_glob for ch in "*?["):
                paths = [p for p in paths if _glob_match(p, path_glob)]
            else:
                prefix = path_glob.rstrip("/") + "/"
                paths = [p for p in paths if p.startswith(prefix) or p == path_glob]
        if not paths:
            return "No indexed files match."
        shown = paths[:MAX_LIST_RESULTS]
        more = f"\n({len(paths) - len(shown)} more not shown.)" if len(paths) > len(shown) else ""
        return f"{len(paths)} files:\n" + "\n".join(shown) + more

    return [search_code, read_file, grep, list_files]


def _glob_match(path: str, pattern: str) -> bool:
    """fnmatch, plus: a pattern without '/' matches the file name anywhere ("*.py")."""
    if fnmatch.fnmatch(path, pattern):
        return True
    if "/" not in pattern:
        return fnmatch.fnmatch(path.rsplit("/", 1)[-1], pattern)
    # "src/**/*.py" should also match "src/a.py".
    return "**/" in pattern and fnmatch.fnmatch(path, pattern.replace("**/", ""))
