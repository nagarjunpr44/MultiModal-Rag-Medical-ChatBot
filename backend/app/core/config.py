import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    PROJECT_NAME: str = "Medibot API"
    API_V1_STR: str = "/api/v1"

    # Groq Settings
    GROQ_API_KEY: str = ""
    # Optional second Groq account; the LLM falls back to it when the primary errors (e.g. 429 rate limit)
    GROQ_API_KEY2: str = ""

    # OpenAI Settings (offline only: Ragas + eval question drafting)
    OPENAI_API_KEY: str | None = None

    # Qdrant Cloud: holds every chunk's dense vector + BM25 sparse vector
    QDRANT_URL: str = ""
    QDRANT_API_KEY: str = ""

    # Anonymous uploads write straight into the prompt's knowledge base; keep off until auth exists (Phase 5)
    ALLOW_UPLOADS: bool = False

    # Same-origin behind nginx in production, so this only needs the dev server's origin
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    LOG_JSON: bool = False  # true in production: one JSON line per event, for log search
    RATE_LIMIT_CHAT: str = "20/minute"  # per IP; Groq's own budget is the real ceiling
    MAX_QUESTION_CHARS: int = 2000
    REDIS_URL: str = "redis://localhost:6379"  # Taskiq broker for background ingestion

    # LangSmith tracing. Read here so the values reach os.environ below: LangChain and @traceable look
    # them up there, and .env alone would only reach pydantic.
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_TRACING: str = "false"
    LANGSMITH_PROJECT: str = "medibot"
    LANGSMITH_ENDPOINT: str = ""

    # Embedding model. Overridable by env so a bake-off is one command per candidate: each tag gets its own
    # collection, and the winner is promoted by moving the alias (index.promote).
    # Bake-off winner (2026-09-17): MedEmbed beat bge-small on dense recall at the same size and speed,
    # and beat hosted OpenAI 3-small once latency is counted (35ms vs 215ms per query).
    EMBED_PROVIDER: str = "sentence-transformers"  # or "openai"
    EMBED_MODEL: str = "abhinand/MedEmbed-small-v0.1"
    EMBED_TAG: str = "medembed-small-v1"
    EMBED_DIM: int = 384
    EMBED_QUERY_PREFIX: str = ""  # MedEmbed needs no query instruction; bge-style models do

    # All runtime state (SQLite, Chroma, uploaded PDFs, extracted images, BM25 corpus) lives here.
    DATA_DIR: Path = BACKEND_DIR / "data"

    # .env sits at the repo root, shared with docker-compose; resolved absolutely so CWD doesn't matter.
    model_config = SettingsConfigDict(env_file=BACKEND_DIR.parent / ".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def raw_dir(self) -> Path:
        return self.DATA_DIR / "raw"

    @property
    def images_dir(self) -> Path:
        return self.DATA_DIR / "images"

    @property
    def parsed_dir(self) -> Path:
        # Docling output cached by file hash, so re-chunking never re-parses a PDF
        return self.DATA_DIR / "parsed"

    @property
    def uploads_dir(self) -> Path:
        # Images users attach to a question, re-encoded and named by content hash
        return self.DATA_DIR / "uploads"

    @property
    def figures_dir(self) -> Path:
        # Figures cropped by Docling, named by image hash: the same logo on 500 pages is stored once
        return self.DATA_DIR / "figures"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.DATA_DIR / 'medibot.db'}"


settings = Settings()

# Tracing is configured through the environment by LangChain, so mirror the settings into it once.
if settings.LANGSMITH_API_KEY:
    os.environ.setdefault("LANGSMITH_API_KEY", settings.LANGSMITH_API_KEY)
    os.environ.setdefault("LANGSMITH_TRACING", settings.LANGSMITH_TRACING)
    os.environ.setdefault("LANGSMITH_PROJECT", settings.LANGSMITH_PROJECT)
    if settings.LANGSMITH_ENDPOINT:
        os.environ.setdefault("LANGSMITH_ENDPOINT", settings.LANGSMITH_ENDPOINT)

settings.raw_dir.mkdir(parents=True, exist_ok=True)
settings.images_dir.mkdir(parents=True, exist_ok=True)
