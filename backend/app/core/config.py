"""Application settings, loaded from environment variables (and an optional .env file).

Every tunable — model names, endpoints, limits — lives here so nothing is hard-coded
in the services. See the repository-root .env.example for the full list.
"""

from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# List settings accept comma-separated env values. NoDecode stops pydantic-settings from
# JSON-decoding them first (which would reject "http://localhost:3000").
CsvList = Annotated[list[str], NoDecode]

LLMProviderName = Literal["groq", "gemini"]


@dataclass(frozen=True)
class LLMProviderConfig:
    name: LLMProviderName
    base_url: str
    api_key: SecretStr
    model: str
    router_model: str
    # Sent as `reasoning_effort` (low|medium|high) for reasoning models; None = parameter omitted.
    reasoning_effort: str | None = None
    router_reasoning_effort: str | None = None  # for the cheap "router" role (routing, answer writing)
    label: str = ""  # e.g. "groq:openai/gpt-oss-120b" (logs, usage stats)


BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- App ---
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    cors_origins: CsvList = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- Database (PostgreSQL + pgvector) ---
    # SQLAlchemy URL using the psycopg (v3) driver, e.g.
    # postgresql+psycopg://user:pass@host:5432/dbname?sslmode=require
    database_url: str = "postgresql+psycopg://voltkart:voltkart@localhost:5432/voltkart"
    # Optional separate login with SELECT-only grants, used by the text-to-SQL executor.
    # Falls back to database_url (still wrapped in a READ ONLY transaction).
    database_readonly_url: str | None = None
    # Postgres schema that holds tables created from uploaded CSVs (kept apart from app tables).
    uploaded_tables_schema: str = "uploaded_data"

    # --- File storage for original uploads ---
    # Originals are kept on local disk (the app runs locally; see README).
    storage_local_dir: Path = BACKEND_DIR / "storage"
    max_upload_mb: int = 25
    allowed_extensions: CsvList = Field(default_factory=lambda: [".csv", ".pdf", ".docx", ".txt", ".md"])

    # --- LLM (Groq primary, Gemini fallback) ---
    # Both providers expose OpenAI-compatible APIs, so one client serves either.
    # Calls go to the primary; on rate-limit / timeout / 5xx they fall back to the fallback.
    llm_primary_provider: LLMProviderName = "groq"
    llm_fallback_provider: LLMProviderName | Literal["none"] = "gemini"

    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # Verified against Groq GET /models on 2026-11-27 (llama-3.3-70b-versatile is not offered).
    groq_model: str = "openai/gpt-oss-120b"
    groq_router_model: str | None = "openai/gpt-oss-20b"  # cheaper model for routing
    groq_reasoning_effort: str | None = "medium"
    groq_router_reasoning_effort: str | None = "low"
    # Second Groq model tried when the main one is rate-limited (it has its own daily token quota).
    groq_backup_model: str | None = "openai/gpt-oss-20b"

    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-3.8-flash"  # verified against GET /models in Phase 6
    gemini_router_model: str | None = None
    gemini_reasoning_effort: str | None = None
    gemini_router_reasoning_effort: str | None = None

    llm_temperature: float = 0.0
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 3
    # On HTTP 429, wait as long as the provider asks (Retry-After / reset headers) up to this cap;
    # if it asks for longer and a fallback provider exists, switch to it instead.
    llm_rate_limit_max_wait_seconds: float = 60.0

    # --- Embeddings ---
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384  # must match the model; baked into the pgvector column by migration
    embedding_device: str = "cpu"
    # Optional instruction prepended to queries (some models want one; bge-small v1.5 scored better without).
    embedding_query_prefix: str = ""
    embedding_batch_size: int = 32
    embedding_warmup: bool = True  # load the model in the background at startup

    # --- Retrieval / SQL limits ---
    rag_top_k: int = 8
    rag_chunks_per_version: int = 2  # best-matching chunks pulled from every version of a relevant family
    # Versions up to this size are given to the model in full, so it can tell whether a newer version
    # really omits a topic (needed to answer "only stated in the older version" honestly).
    rag_full_document_max_chars: int = 6000
    rag_max_families: int = 3
    chunk_max_chars: int = 1200
    sql_row_limit: int = 200
    # NOLOGIN role that LLM-generated SQL runs as: SELECT on the uploaded-data schema only.
    sql_reader_role: str = "voltkart_sql_reader"
    sql_max_attempts: int = 3  # generation + self-correction retries
    sql_statement_timeout_ms: int = 10_000
    memory_window_turns: int = 10

    # --- Web search (bonus) ---
    web_search_provider: Literal["none", "tavily"] = "none"
    tavily_api_key: SecretStr | None = None

    @field_validator("cors_origins", "allowed_extensions", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        # Allow comma-separated strings in env vars, e.g. CORS_ORIGINS=http://a,http://b
        if isinstance(v, str) and not v.strip().startswith("["):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @field_validator("storage_local_dir")
    @classmethod
    def _anchor_storage_dir(cls, v: Path) -> Path:
        # Relative paths resolve against backend/, not the current working directory.
        return v if v.is_absolute() else BACKEND_DIR / v

    def provider_config(self, name: LLMProviderName) -> LLMProviderConfig | None:
        """Connection details for one provider, or None if its API key is missing."""
        key: SecretStr | None = getattr(self, f"{name}_api_key")
        if key is None or not key.get_secret_value().strip():
            return None
        model: str = getattr(self, f"{name}_model")
        return LLMProviderConfig(
            name=name,
            base_url=getattr(self, f"{name}_base_url"),
            api_key=key,
            model=model,
            router_model=getattr(self, f"{name}_router_model") or model,
            reasoning_effort=getattr(self, f"{name}_reasoning_effort") or None,
            router_reasoning_effort=getattr(self, f"{name}_router_reasoning_effort") or None,
            label=f"{name}:{model}",
        )

    @property
    def llm_providers(self) -> list[LLMProviderConfig]:
        """Configured providers in call order: primary first, then fallback."""
        order: list[LLMProviderName] = [self.llm_primary_provider]
        fallback = self.llm_fallback_provider
        if fallback != "none" and fallback != self.llm_primary_provider:
            order.append(fallback)
        chain: list[LLMProviderConfig] = []
        for name in order:
            cfg = self.provider_config(name)
            if cfg is None:
                continue
            chain.append(cfg)
            backup = getattr(self, f"{name}_backup_model", None)
            if backup and backup != cfg.model:
                # Same provider, different model: separate quota, used only when the main one fails.
                chain.append(replace(cfg, model=backup, router_model=backup, label=f"{name}:{backup}"))
        return chain

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_providers)


@lru_cache
def get_settings() -> Settings:
    return Settings()
