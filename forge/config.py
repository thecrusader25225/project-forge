from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FORGE_",
        env_file=".env",
        extra="ignore",
    )

    database_url: str = "sqlite:///./data/forge.db"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:4b"
    ollama_enabled: bool = True
    ollama_timeout_seconds: int = 180
    request_timeout_seconds: int = 20
    user_agent: str = "ProjectForge/0.1"
    github_token: str | None = None
    max_items_per_query: int = 20

    ollama_embedding_model: str = "nomic-embed-text"
    embedding_batch_size: int = 32
    semantic_similarity_threshold: float = 0.72


    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT

    @property
    def data_dir(self) -> Path:
        return PROJECT_ROOT / "data"

    @property
    def sources_file(self) -> Path:
        return PROJECT_ROOT / "config" / "sources.yaml"


@lru_cache
def get_settings() -> Settings:
    return Settings()
