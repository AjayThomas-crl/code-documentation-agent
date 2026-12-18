"""Application settings, loaded from environment variables and `backend/.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"

    # Comma-separated list of origins allowed to call the API (the Next.js dev server by default).
    cors_origins: str = "http://localhost:3000"

    # Where clones, the vector store and SQLite live.
    data_dir: Path = BACKEND_DIR / "data"

    # Chat agent: DeepSeek primary, Gemini fallback.
    deepseek_api_key: SecretStr | None = None
    llm_model: str = "deepseek-flash"
    gemini_api_key: SecretStr | None = None
    llm_fallback_model: str = "gemini-3.6-flash"

    llm_temperature: float = 0.2
    # Tool-calling rounds per question before the agent must answer with what it has.
    agent_max_tool_rounds: int = 6

    # Embeddings: Gemini (free tier) or a local fastembed model.
    embedding_provider: Literal["gemini", "local"] = "gemini"
    embedding_model: str = "gemini-embedding-001"
    local_embedding_model: str = "jinaai/jina-embeddings-v2-base-code"

    embedding_dim: int = 768
    # Most texts per embedding request (the API's limit is 100).
    embedding_batch_size: int = 100
    # Gemini free-tier embedding quota, per project per minute. The 429 error names the token
    # quota ("embed_content_free_tier_tokens, limit: 30000"); raise these on a paid tier.
    embedding_tokens_per_minute: int = 30_000
    embedding_requests_per_minute: int = 100
    # Use only this share of the quota, leaving room for token-estimate error and chat queries.
    embedding_quota_headroom: float = 0.85
    # Length of the quota window in seconds (Gemini's quotas are per minute; tests shorten it).
    embedding_quota_window_s: float = 60.0
    # Consecutive rate-limit (429) responses tolerated before an indexing job gives up.
    embedding_max_retries: int = 6

    # Ingestion limits.
    clone_timeout_s: int = 180
    max_files: int = 2000
    max_file_bytes: int = 500_000
    chunk_max_bytes: int = 1500
    # Line-window fallback for files tree-sitter can't parse.
    fallback_window_lines: int = 60
    fallback_overlap_lines: int = 10
    # Indexing jobs that may run at the same time (free-tier quotas are per project).
    max_concurrent_index_jobs: int = 1

    # Speech-to-text: local faster-whisper.
    whisper_model: str = "base.en"
    whisper_device: Literal["cpu", "cuda", "auto"] = "cpu"
    whisper_compute_type: str = "int8"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
