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

    # Embeddings: Gemini (free tier) or a local fastembed model.
    embedding_provider: Literal["gemini", "local"] = "gemini"
    embedding_model: str = "gemini-embedding-001"
    local_embedding_model: str = "jinaai/jina-embeddings-v2-base-code"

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
