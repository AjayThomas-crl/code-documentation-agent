"""Embedding providers.

Embedders are synchronous; the indexing pipeline calls them from a worker thread. Providers with a
quota advertise it through `limits`, and the pipeline paces requests to stay under it.
"""

import math
import re
from dataclasses import dataclass
from typing import Protocol

from app.config import Settings


class EmbeddingError(RuntimeError):
    """Embedding failed in a way retrying won't fix. The message is safe to show users."""


class RateLimitedError(RuntimeError):
    """The provider returned 429. `retry_after` is the suggested wait in seconds, if known."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Embedder(Protocol):
    @property
    def name(self) -> str:
        """Identifies the vector space. Vectors from embedders with different names don't mix."""
        ...

    @property
    def limits(self) -> "QuotaLimits | None":
        """Per-minute quota to pace requests against, or None for unlimited (local) embedders."""
        ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


@dataclass(frozen=True)
class QuotaLimits:
    tokens_per_minute: int
    requests_per_minute: int


def normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else list(vec)


_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s")


class GeminiEmbedder:
    """Gemini embeddings via the google-genai SDK.

    Documents use the RETRIEVAL_DOCUMENT task type and questions use CODE_RETRIEVAL_QUERY, which
    gemini-embedding-001 provides for finding code from natural-language questions. Vectors are
    truncated to `dim` dimensions (Matryoshka) and re-normalized, as the docs require below 3072.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-embedding-001",
        dim: int = 768,
        limits: QuotaLimits | None = None,
    ) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._dim = dim
        self._limits = limits

    @property
    def name(self) -> str:
        return f"gemini:{self._model}:{self._dim}"

    @property
    def limits(self) -> QuotaLimits | None:
        return self._limits

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, "RETRIEVAL_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "CODE_RETRIEVAL_QUERY")[0]

    def _embed(self, texts: list[str], task_type: str) -> list[list[float]]:
        from google.genai import errors, types

        if not texts:
            return []
        try:
            resp = self._client.models.embed_content(
                model=self._model,
                contents=texts,
                config=types.EmbedContentConfig(
                    task_type=task_type, output_dimensionality=self._dim
                ),
            )
        except errors.ClientError as exc:
            if exc.code == 429:
                match = _RETRY_DELAY_RE.search(str(exc))
                raise RateLimitedError(
                    "Gemini embedding rate limit reached",
                    retry_after=float(match.group(1)) if match else None,
                ) from exc
            if exc.code in (400, 401, 403):
                raise EmbeddingError(
                    f"Gemini rejected the embedding request: {exc.message}"
                ) from exc
            raise EmbeddingError(f"Gemini embedding failed ({exc.code}).") from exc
        except errors.ServerError as exc:
            raise RateLimitedError(f"Gemini server error ({exc.code})") from exc

        vectors = [normalize(list(e.values or [])) for e in resp.embeddings or []]
        if len(vectors) != len(texts):
            raise EmbeddingError("Gemini returned a different number of embeddings than requested.")
        return vectors


class LocalEmbedder:
    """fastembed (ONNX, CPU). No API key or quota; the model downloads on first use."""

    def __init__(self, model: str) -> None:
        self._model_name = model
        self._model = None

    @property
    def name(self) -> str:
        return f"local:{self._model_name}"

    @property
    def limits(self) -> QuotaLimits | None:
        return None

    def _load(self):
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self._model_name)
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [normalize(v.tolist()) for v in self._load().embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return normalize(next(iter(self._load().query_embed(text))).tolist())


def create_embedder(settings: Settings) -> Embedder:
    if settings.embedding_provider == "local":
        return LocalEmbedder(settings.local_embedding_model)
    if settings.gemini_api_key is None:
        raise EmbeddingError(
            "GEMINI_API_KEY is not set. Add it to backend/.env, or set EMBEDDING_PROVIDER=local."
        )
    return GeminiEmbedder(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.embedding_model,
        dim=settings.embedding_dim,
        limits=QuotaLimits(
            tokens_per_minute=settings.embedding_tokens_per_minute,
            requests_per_minute=settings.embedding_requests_per_minute,
        ),
    )
