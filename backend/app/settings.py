"""Validated application settings.

Environment variables are read once; `get_settings()` is cached. Defaults match
`docker-compose.yml` so a fresh checkout works without a .env file.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _split_paths(value: object) -> list[Path]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [Path(str(v)).expanduser().resolve() for v in value]
    raw = str(value)
    if raw.startswith("["):
        import json

        return [Path(str(v)).expanduser().resolve() for v in json.loads(raw)]
    return [Path(part.strip()).expanduser().resolve() for part in raw.split(",") if part.strip()]


def _split_strs(value: object) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    raw = str(value)
    if raw.startswith("["):
        import json

        return [str(v).strip() for v in json.loads(raw) if str(v).strip()]
    return [part.strip() for part in raw.split(",") if part.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Memoir"
    env: str = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://memoir:memoir@localhost:5432/memoir"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    collection_prefix: str = "memoir"

    data_dir: Path = BACKEND_ROOT / "data"
    cache_dir: Path = BACKEND_ROOT / "data" / "cache"
    allowed_roots: Annotated[list[Path], NoDecode] = Field(
        default_factory=lambda: [(BACKEND_ROOT / "data").resolve()]
    )
    watch_roots: Annotated[list[Path], NoDecode] = Field(default_factory=list)
    max_file_mb: int = 100

    chunk_tokens: int = 500
    chunk_overlap_tokens: int = 60

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    embedding_version: int = 1
    sparse_model: str = "Qdrant/bm25"
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    fastembed_threads: int = 8

    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "ministral-3:3b"
    ollama_vlm_model: str = "qwen2.5vl:3b"
    ollama_timeout_s: float = 120.0
    ollama_num_ctx: int = 8192
    ollama_max_tokens: int = 700
    vlm_enabled: bool = True
    ocr_enabled: bool = True
    whisper_enabled: bool = True
    whisper_model: str = "base.en"
    whisper_device: str = "cpu"
    gliner_enabled: bool = True
    gliner_device: str = "cpu"
    gliner_model: str = "gliner-community/gliner_small-v2.5"

    google_api_key: str | None = None
    cloud_poll_seconds: int = 60
    max_context_tokens: int = 5000
    max_evidence_chunks: int = 10
    max_related: int = 5
    max_history_messages: int = 6

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    prompt_version: str = "v2"
    parser_version: str = "v2"
    enable_llm_verify: bool = False
    allow_remote_ollama: bool = False

    @field_validator("allowed_roots", "watch_roots", mode="before")
    @classmethod
    def _paths(cls, value: object) -> list[Path]:
        return _split_paths(value)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _origins(cls, value: object) -> list[str]:
        return _split_strs(value)

    @field_validator("data_dir", "cache_dir", mode="before")
    @classmethod
    def _path(cls, value: object) -> Path:
        return Path(str(value)).expanduser().resolve()

    @property
    def chunk_collection(self) -> str:
        model_slug = self.embedding_model.rsplit("/", 1)[-1].replace("-", "_").replace(".", "_")
        return f"{self.collection_prefix}__{model_slug}__v{self.embedding_version}__chunks"

    @property
    def centroid_collection(self) -> str:
        model_slug = self.embedding_model.rsplit("/", 1)[-1].replace("-", "_").replace(".", "_")
        return f"{self.collection_prefix}__{model_slug}__v{self.embedding_version}__centroids"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings


def reset_settings_cache() -> None:
    get_settings.cache_clear()


__all__ = ["BACKEND_ROOT", "Settings", "get_settings", "os", "reset_settings_cache"]
