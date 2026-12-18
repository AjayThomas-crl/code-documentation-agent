"""Split source files into line-addressed chunks.

Code is split on syntax boundaries using tree-sitter: whole top-level definitions are grouped up
to a size budget, and a definition that is too big on its own (a large class) is split at its
members. A chunk never ends in the middle of a function unless that single function is huge.
Docs, unknown languages and anything tree-sitter can't parse fall back to overlapping line
windows. Either way every chunk records exact 1-based, inclusive line numbers and its text is
taken verbatim from those lines, so citations always point at the right code.
"""

import hashlib
import logging
from dataclasses import dataclass, field

from tree_sitter import Node, Parser
from tree_sitter_language_pack import get_language

from app.ingestion.filters import DOC_LANGUAGES, SourceFile

log = logging.getLogger(__name__)

# Characters of chunk text sent to the embedding model. gemini-embedding-001 accepts 2,048 input
# tokens and dense code runs ~3 characters per token, so 5,000 characters stays under the limit.
EMBED_TEXT_MAX_CHARS = 5000


@dataclass(frozen=True)
class Chunk:
    path: str
    language: str
    start_line: int  # 1-based, inclusive
    end_line: int  # 1-based, inclusive
    text: str
    symbols: tuple[str, ...] = field(default_factory=tuple)
    scope: tuple[str, ...] = field(default_factory=tuple)

    @property
    def id(self) -> str:
        return f"{self.path}:{self.start_line}-{self.end_line}"

    def embed_text(self) -> str:
        """Text sent to the embedding model: a small header for context, then the code."""
        header = f"File: {self.path}\n"
        if self.scope:
            header += f"Scope: {' > '.join(self.scope)}\n"
        if self.symbols:
            header += f"Defines: {', '.join(self.symbols[:12])}\n"
        return (header + "\n" + self.text)[:EMBED_TEXT_MAX_CHARS]

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.embed_text().encode()).hexdigest()


def chunk_file(
    file: SourceFile,
    *,
    max_bytes: int = 1500,
    window_lines: int = 60,
    overlap_lines: int = 10,
) -> list[Chunk]:
    lines = file.text.splitlines()
    if not lines:
        return []
    if file.language not in DOC_LANGUAGES:
        try:
            chunks = _syntax_chunks(file, lines, max_bytes)
            if chunks:
                return _split_oversized(chunks, lines, window_lines, overlap_lines)
        except Exception as exc:  # parser missing, grammar download failed, parse error...
            log.debug("tree-sitter chunking failed for %s (%s): %s", file.path, file.language, exc)
    return _window_chunks(file, lines, window_lines, overlap_lines)


@dataclass
class _Span:
    start_row: int  # 0-based, inclusive
    end_row: int  # 0-based, inclusive
    symbols: list[str]
    scope: tuple[str, ...]


_DEF_HINTS = (
    "function", "method", "class", "struct", "interface", "enum", "trait", "impl", "module",
    "type_alias", "type_declaration", "namespace", "constructor", "macro",
)  # fmt: skip

_MAX_DEPTH = 4


def _node_name(node: Node) -> str | None:
    name = node.child_by_field_name("name")
    return name.text.decode(errors="replace") if name is not None and name.text else None


def _definition_name(node: Node) -> str | None:
    """Name of a function/class/... node, looking through wrappers like decorators and exports."""
    if any(h in node.type for h in _DEF_HINTS):
        name = _node_name(node)
        if name:
            return name
    for child in node.named_children[:3]:
        if any(h in child.type for h in _DEF_HINTS):
            name = _node_name(child)
            if name:
                return name
    return None


def _container_body(node: Node) -> list[Node]:
    """Children worth splitting at when a node is too big (class members, module items...)."""
    body = node.child_by_field_name("body")
    if body is None:
        # Wrappers (export, decorated definition) hold the real definition as a child.
        for child in node.named_children:
            body = child.child_by_field_name("body")
            if body is not None:
                break
    candidates = body.named_children if body is not None else node.named_children
    return candidates if len(candidates) > 1 else []


def _collect(nodes: list[Node], max_bytes: int, scope: tuple[str, ...], depth: int) -> list[_Span]:
    """Greedily group sibling nodes into spans of at most ~max_bytes, recursing into big ones."""
    spans: list[_Span] = []
    group: list[Node] = []

    def flush() -> None:
        if group:
            symbols = [n for n in (_definition_name(g) for g in group) if n]
            spans.append(_Span(group[0].start_point.row, group[-1].end_point.row, symbols, scope))
            group.clear()

    for node in nodes:
        size = node.end_byte - node.start_byte
        if size > max_bytes:
            flush()
            children = _container_body(node) if depth < _MAX_DEPTH else []
            if children:
                name = _definition_name(node)
                inner_scope = (*scope, name) if name else scope
                spans.extend(_collect(children, max_bytes, inner_scope, depth + 1))
            else:
                name = _definition_name(node)
                spans.append(
                    _Span(node.start_point.row, node.end_point.row, [name] if name else [], scope)
                )
            continue
        if group and node.end_byte - group[0].start_byte > max_bytes:
            flush()
        group.append(node)
    flush()
    return spans


def _syntax_chunks(file: SourceFile, lines: list[str], max_bytes: int) -> list[Chunk]:
    parser = Parser(get_language(file.language))
    tree = parser.parse(file.text.encode())
    root = tree.root_node
    if root.has_error and root.named_child_count <= 1:
        return []  # mostly unparseable; let the caller use line windows

    spans = sorted(_collect(root.named_children, max_bytes, (), 0), key=lambda s: s.start_row)
    if not spans:
        return []

    # Make spans tile the file: each span absorbs the gap before it (comments, decorators, a class
    # header and docstring...), and the last one runs to the end of the file. Chunks never overlap.
    chunks: list[Chunk] = []
    next_row = 0
    last_row = len(lines) - 1
    for i, span in enumerate(spans):
        start = min(next_row, span.start_row)
        end = last_row if i == len(spans) - 1 else max(span.end_row, start)
        end = min(end, last_row)
        if end < next_row:
            continue  # fully covered by the previous span (nested node on the same line)
        start = max(start, next_row)
        next_row = end + 1
        text = "\n".join(lines[start : end + 1])
        if not text.strip():
            continue
        chunks.append(
            Chunk(
                path=file.path,
                language=file.language,
                start_line=start + 1,
                end_line=end + 1,
                text=text,
                symbols=tuple(dict.fromkeys(span.symbols)),
                scope=span.scope,
            )
        )
    return chunks


def _window_chunks(file: SourceFile, lines: list[str], window: int, overlap: int) -> list[Chunk]:
    return [
        Chunk(path=file.path, language=file.language, start_line=s, end_line=e, text=t)
        for s, e, t in _windows(lines, 1, len(lines), window, overlap)
    ]


def _windows(
    lines: list[str], first: int, last: int, window: int, overlap: int
) -> list[tuple[int, int, str]]:
    """Overlapping (start, end, text) windows over 1-based lines first..last."""
    if window <= 0 or not 0 <= overlap < window:
        raise ValueError("window must be positive and overlap smaller than window")
    out = []
    start = first
    while start <= last:
        end = min(start + window - 1, last)
        text = "\n".join(lines[start - 1 : end])
        if text.strip():
            out.append((start, end, text))
        if end == last:
            break
        start += window - overlap
    return out


def _split_oversized(
    chunks: list[Chunk], lines: list[str], window: int, overlap: int
) -> list[Chunk]:
    """Re-split syntax chunks that span far more lines than a window (e.g. long data tables)."""
    out: list[Chunk] = []
    for c in chunks:
        if c.end_line - c.start_line + 1 <= window * 2:
            out.append(c)
            continue
        for s, e, t in _windows(lines, c.start_line, c.end_line, window, overlap):
            out.append(
                Chunk(
                    path=c.path,
                    language=c.language,
                    start_line=s,
                    end_line=e,
                    text=t,
                    symbols=c.symbols,
                    scope=c.scope,
                )
            )
    return _dedupe(out)


def _dedupe(chunks: list[Chunk]) -> list[Chunk]:
    """Drop chunks whose line range repeats an earlier one (keeps chunk IDs unique)."""
    seen: set[str] = set()
    out = []
    for c in chunks:
        if c.id not in seen:
            seen.add(c.id)
            out.append(c)
    return out
