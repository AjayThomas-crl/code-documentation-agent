"""Find, check and resolve the citations in an answer.

The model is told to cite as `[path/to/file.py:L10-L24]` (or `[file.py:L7]` for one line). Each
citation is verified against the checkout and against the lines the agent read this turn (plus
lines verified in earlier answers of the same thread):

- verified: the file exists, the lines exist, and the agent saw all of them.
- adjusted: the agent saw only part of the range; the citation is narrowed to that part.
- rejected: missing file, lines out of range, or lines the agent never read.
"""

import re
from typing import Literal

from pydantic import BaseModel

from app.agent.context import RepoContext
from app.repo_files import read_lines

# A path without whitespace, brackets or colons, then :L<start> or :L<start>-L<end> (or -<end>).
CITATION_RE = re.compile(r"\[([^\[\]\s:]+):L(\d+)(?:-L?(\d+))?\]")
# The same with the path optional, to catch shorthand like "[L12-L30]" after a full citation.
_ANY_CITATION_RE = re.compile(r"\[(?:([^\[\]\s:]+):)?L(\d+)(?:-L?(\d+))?\]")

MAX_SNIPPET_LINES = 40


class Citation(BaseModel):
    marker: str  # exactly as written in the answer, e.g. "[src/a.py:L3-L9]"
    path: str
    start_line: int
    end_line: int
    status: Literal["verified", "adjusted"]
    snippet: list[str]
    github_url: str | None


class RejectedCitation(BaseModel):
    marker: str
    reason: str


def normalize_citations(text: str) -> str:
    """Expand shorthand citations ("[L12-L30]") to the file of the closest preceding full one.

    Models sometimes drop the path when citing the same file repeatedly. Shorthand with no full
    citation before it is left as is (it isn't a recognizable citation).
    """
    last_path: str | None = None

    def expand(m: re.Match[str]) -> str:
        nonlocal last_path
        path, start, end = m.group(1), m.group(2), m.group(3)
        if path:
            last_path = path
            return m.group(0)
        if last_path is None:
            return m.group(0)
        return f"[{last_path}:L{start}" + (f"-L{end}" if end else "") + "]"

    return _ANY_CITATION_RE.sub(expand, text)


def find_citations(text: str) -> list[tuple[str, str, int, int]]:
    """(marker, path, start, end) for each distinct citation, in order of first appearance."""
    seen: set[str] = set()
    found = []
    for m in CITATION_RE.finditer(text):
        marker = m.group(0)
        if marker in seen:
            continue
        seen.add(marker)
        start = int(m.group(2))
        end = int(m.group(3)) if m.group(3) else start
        found.append((marker, m.group(1).removeprefix("./"), min(start, end), max(start, end)))
    return found


def verify_citations(text: str, ctx: RepoContext) -> tuple[list[Citation], list[RejectedCitation]]:
    verified: list[Citation] = []
    rejected: list[RejectedCitation] = []
    for marker, path, start, end in find_citations(text):
        try:
            lines = read_lines(ctx.root, path)
        except (ValueError, FileNotFoundError):
            rejected.append(RejectedCitation(marker=marker, reason="file not in repository"))
            continue
        if start < 1 or start > len(lines):
            rejected.append(RejectedCitation(marker=marker, reason="lines outside the file"))
            continue
        end = min(end, len(lines))

        if ctx.seen.contains(path, start, end):
            status: Literal["verified", "adjusted"] = "verified"
        else:
            overlap = ctx.seen.best_overlap(path, start, end)
            if overlap is None:
                rejected.append(
                    RejectedCitation(marker=marker, reason="the agent did not read these lines")
                )
                continue
            start, end, status = overlap[0], overlap[1], "adjusted"

        snippet = lines[start - 1 : min(end, start + MAX_SNIPPET_LINES - 1)]
        verified.append(
            Citation(
                marker=marker,
                path=path,
                start_line=start,
                end_line=end,
                status=status,
                snippet=snippet,
                github_url=ctx.github_url(path, start, end),
            )
        )
    return verified, rejected
