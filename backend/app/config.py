"""Application settings, read from environment variables (prefix PGR_)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PGR_", env_file=".env", extra="ignore")

    # Core
    env: str = "development"
    database_url: str = "postgresql+psycopg://pgr:pgr@localhost:5432/pgr"
    secret_key: str = "dev-only-change-me"  # MUST be overridden in production
    access_token_minutes: int = 60 * 24 * 14
    cors_origins: str = "http://localhost:3000"
    cookie_secure: bool = False

    # Storage (scans, page images, generated ebooks, cached book files)
    data_dir: Path = Path("/data/pgr")

    # Project Gutenberg sources. Official feeds only (see docs/RESEARCH.md).
    pg_base_url: str = "https://www.gutenberg.org"
    pg_catalog_csv_url: str = "https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz"
    pg_rdf_tar_url: str = "https://www.gutenberg.org/cache/epub/feeds/rdf-files.tar.bz2"
    pg_today_rss_url: str = "https://www.gutenberg.org/cache/epub/feeds/today.rss"
    # Book files can be served from a private mirror (rsync, see docs/DEPLOYMENT.md).
    # When unset, files are fetched from pg_base_url on demand and cached.
    pg_files_mirror_url: str | None = None
    # Minimum seconds between requests to gutenberg.org (their robot policy uses 2s).
    pg_request_interval: float = 2.0
    pg_user_agent: str = "GutenbergReimagined/0.1 (+https://github.com/himi19122005/gutenberg_clone)"
    book_cache_days: int = 30

    # OCR / analysis
    tesseract_cmd: str = "tesseract"
    tessdata_dir: str | None = None  # e.g. /opt/tessdata_best
    ocr_default_lang: str = "eng"
    # Optional local LLM (Ollama). Only used for hard passages; never required.
    ollama_url: str | None = None
    ollama_model: str = "qwen2.5:3b-instruct"
    lexicon_path: Path | None = None  # word frequency list built from PG texts

    # Worker
    worker_poll_seconds: float = 1.0
    task_claim_minutes: int = 30

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.env == "production":
        if s.secret_key == "dev-only-change-me" or len(s.secret_key) < 32:
            raise RuntimeError("PGR_SECRET_KEY must be set to a random value of at least 32 characters in production.")
        if not s.cookie_secure:
            raise RuntimeError("PGR_COOKIE_SECURE must be true in production (the site must be served over HTTPS).")
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s
