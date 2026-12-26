"""Centralized, environment-driven configuration (12-factor).

Every tunable — including all model names — lives here. Nothing else in the
codebase should hardcode a model identifier.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CsvList = Annotated[list[str], NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- runtime -----------------------------------------------------------
    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "KnowledgeOS"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_json: bool = False

    # --- databases -----------------------------------------------------------
    # Runtime role: non-owner, RLS enforced.
    database_url: str = "postgresql+asyncpg://knowledgeos_app:knowledgeos_app@127.0.0.1:5433/knowledgeos"
    # Owner role: migrations and system maintenance jobs (retention purge, invitation lookup).
    admin_database_url: str = "postgresql+asyncpg://knowledgeos:knowledgeos@127.0.0.1:5433/knowledgeos"
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_statement_timeout_ms: int = 30_000

    redis_url: str = "redis://127.0.0.1:6380/0"

    # --- object storage ------------------------------------------------------
    s3_endpoint_url: str | None = "http://127.0.0.1:8333"
    s3_access_key: str = "knowledgeos"
    s3_secret_key: str = "knowledgeos-secret"
    s3_bucket: str = "knowledgeos"
    s3_region: str = "us-east-1"

    # --- security --------------------------------------------------------------
    jwt_secret: str = Field(default="dev-only-change-me-dev-only-change-me-0123456789", min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "knowledgeos"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 14
    cookie_secure: bool = False
    cookie_domain: str | None = None
    cors_origins: CsvList = ["http://localhost:3000"]
    # Fernet key (urlsafe base64, 32 bytes). Derived from jwt_secret if empty (dev only).
    encryption_key: str = ""

    # --- uploads -----------------------------------------------------------------
    max_upload_mb: int = 50
    allowed_extensions: CsvList = [".pdf", ".docx", ".txt", ".md", ".markdown", ".csv", ".html", ".htm", ".json"]

    # --- rate limiting / quotas -------------------------------------------------
    rate_limit_per_minute_user: int = 120
    rate_limit_per_minute_auth: int = 20
    default_monthly_token_quota: int = 5_000_000
    default_requests_per_minute: int = 60

    # --- AI ----------------------------------------------------------------------
    # auto => "openai" when OPENAI_API_KEY is set, otherwise "fake" (deterministic, offline).
    ai_provider: Literal["auto", "openai", "fake"] = "auto"
    openai_api_key: str | None = None
    openai_base_url: str | None = None
    openai_timeout_seconds: float = 60.0
    openai_max_retries: int = 3
    openai_tracing_enabled: bool = False

    model_chat_default: str = "gpt-5.6-luna"
    model_fast: str = "gpt-5.4-mini"
    # LLM-as-judge model for evaluations; empty = model_chat_default.
    model_eval_judge: str = ""
    model_embedding: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    allowed_chat_models: CsvList = ["gpt-5.6-luna", "gpt-5.5", "gpt-5.4", "gpt-5.4-mini", "gpt-4.1"]
    embedding_batch_size: int = 64

    # RAG defaults (overridable per assistant / request)
    rag_top_k: int = 8
    rag_candidate_k: int = 30
    rag_context_token_budget: int = 6000
    rag_max_chunks_per_document: int = 4
    rag_rrf_k: int = 60

    # Keyword ranking: ts_rank (frequency, ~4x cheaper on broad matches) or ts_rank_cd (cover density).
    rag_keyword_rank: Literal["ts_rank", "ts_rank_cd"] = "ts_rank"
    # Semantic search. "exact" (default) scans every embedding in the KB: perfect recall, cost linear
    # in KB size (~40-50 ms at 6k chunks, ~450-680 ms at 62k on a laptop). "hnsw": for KBs with at
    # least rag_hnsw_min_chunks chunks, an HNSW walk collects limit*overfetch candidates, then the
    # permission/version filters apply, falling back to exact when fewer than limit survive.
    # Measured recall@30 vs exact on a 62k-chunk KB (synthetic embeddings) was only ~0.85 at
    # ef_search=400 (33 ms), so it is opt-in: check recall on real data first with
    # scripts/hnsw_recall.py (docs/PERFORMANCE.md).
    rag_semantic_strategy: Literal["exact", "hnsw"] = "exact"
    rag_hnsw_min_chunks: int = Field(default=20_000, ge=0)
    rag_hnsw_ef_search: int = Field(default=400, ge=10, le=1000)
    rag_hnsw_overfetch: int = Field(default=2, ge=1, le=20)

    # Agents
    agent_max_turns: int = 10
    agent_timeout_seconds: float = 180.0

    # Input guardrail (agent runs, and chat turns when guardrail_screen_chat). The pattern screen
    # always runs first; the model classifier then screens what passes.
    # auto => model classifier only when a real provider is configured.
    guardrail_mode: Literal["auto", "heuristic", "model"] = "auto"
    model_guardrail: str = ""  # empty = model_fast
    guardrail_block_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    guardrail_fail_closed: bool = False  # block when the classifier call fails (default: allow, log)
    guardrail_max_input_chars: int = 8000
    guardrail_screen_chat: bool = True  # also screen chat-mode (RAG) messages, not only agent runs

    # Conversation context
    history_token_budget: int = 3000
    summary_trigger_messages: int = 10  # unsummarized messages outside the window before summarizing
    memory_min_score: float = 0.2
    memory_recall_k: int = 5

    # MCP / outbound HTTP (SSRF guard)
    mcp_allowed_hosts: CsvList = []  # hosts allowed even if private (e.g. docker service names)
    outbound_http_timeout_seconds: float = 15.0

    # Worker failure recovery. A job whose worker died is re-dispatched by the
    # ``maintenance.recover_stalled`` beat job once it has been running/queued this long.
    # Must exceed the longest legitimate job (agent runs are capped at 600 s).
    stale_job_seconds: int = 900
    stale_eval_seconds: int = 7200
    # Redis broker redelivers unacknowledged (acks_late) tasks after this many seconds.
    worker_visibility_timeout_seconds: int = 1800

    # Retention
    default_conversation_retention_days: int = 365
    soft_delete_purge_days: int = 7

    # --- billing ------------------------------------------------------------------
    # Plans, trials, Razorpay checkout and renewals (app.modules.billing). Only the mock gateway
    # exists: it follows Razorpay's order -> checkout -> signature -> webhook flow with fake money.
    billing_enabled: bool = True  # false = no plan limits (self-hosted / internal deployments)
    payment_provider: Literal["mock"] = "mock"
    billing_trial_days: int = Field(default=14, ge=0, le=90)
    billing_grace_days: int = Field(default=7, ge=0, le=60)  # past_due before dropping to Free
    billing_gst_percent: int = Field(default=18, ge=0, le=50)
    billing_currency: Literal["INR"] = "INR"
    razorpay_key_id: str = "rzp_test_mockKnowledgeOS"
    razorpay_key_secret: str = "mock-key-secret-not-for-production"
    razorpay_webhook_secret: str = "mock-webhook-secret-not-for-production"

    @field_validator("cors_origins", "allowed_extensions", "allowed_chat_models", "mcp_allowed_hosts", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip().startswith("["):
            return [p.strip() for p in v.split(",") if p.strip()]
        return v

    @property
    def resolved_ai_provider(self) -> Literal["openai", "fake"]:
        if self.ai_provider == "auto":
            return "openai" if self.openai_api_key else "fake"
        return self.ai_provider

    @property
    def guardrail_model_enabled(self) -> bool:
        if self.guardrail_mode == "auto":
            return self.resolved_ai_provider == "openai"
        return self.guardrail_mode == "model"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def _production_safety(self) -> Settings:
        """Refuse to start in production with development defaults."""
        if self.environment != "production":
            return self
        problems = []
        if self.jwt_secret.startswith("dev-only"):
            problems.append("JWT_SECRET must be set to a strong random value")
        if not self.encryption_key:
            problems.append("ENCRYPTION_KEY (Fernet key) must be set")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true (HTTPS)")
        if self.s3_secret_key == "knowledgeos-secret" or "knowledgeos_app:knowledgeos_app@" in self.database_url:
            problems.append("default database / object storage credentials must be replaced")
        if any(o.startswith("http://") and "localhost" not in o for o in self.cors_origins):
            problems.append("CORS_ORIGINS must use https")
        if self.billing_enabled and self.payment_provider == "mock":
            problems.append("BILLING_ENABLED with the mock payment gateway is not allowed (set BILLING_ENABLED=false)")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
