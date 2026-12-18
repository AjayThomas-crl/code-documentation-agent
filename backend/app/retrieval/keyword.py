"""BM25 keyword search tuned for code identifiers.

Embeddings are good at meaning but often miss exact identifiers like `parse_config` or
`HttpClient`. BM25 over identifier-aware tokens catches those.
"""

import re
from collections.abc import Iterable

from rank_bm25 import BM25Okapi

from app.ingestion.chunker import Chunk

_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def tokenize(text: str) -> list[str]:
    """Lowercased tokens: each identifier whole, plus its snake_case and camelCase parts.

    `getUserName` -> getusername, get, user, name. `parse_config` -> parse_config, parse, config.
    """
    tokens: list[str] = []
    for word in _WORD_RE.findall(text):
        lower = word.lower()
        tokens.append(lower)
        parts = [p for piece in word.split("_") for p in _CAMEL_RE.findall(piece)]
        if len(parts) > 1:
            tokens.extend(p.lower() for p in parts if len(p) > 1)
    return tokens


class KeywordIndex:
    def __init__(self, chunks: Iterable[Chunk]) -> None:
        self.chunks: dict[str, Chunk] = {c.id: c for c in chunks}
        self._ids = list(self.chunks)
        corpus = [
            tokenize(f"{c.path} {' '.join(c.symbols)} {c.text}") for c in self.chunks.values()
        ]
        self._bm25 = BM25Okapi(corpus) if corpus else None

    def search(self, query: str, k: int) -> list[tuple[str, float]]:
        terms = tokenize(query)
        if self._bm25 is None or not terms:
            return []
        scores = self._bm25.get_scores(terms)
        ranked = sorted(
            ((self._ids[i], float(s)) for i, s in enumerate(scores) if s > 0),
            key=lambda pair: pair[1],
            reverse=True,
        )
        return ranked[:k]
