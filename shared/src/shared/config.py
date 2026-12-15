"""Base configuration with validation and safe defaults.

All settings are environment-configurable. No credentials are hardcoded.
Missing required credentials are reported safely at startup.
Mock provider execution does not require real AI credentials.

See design.md §10.4, architecture-design.md §10.4.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """PostgreSQL connection settings.

    All values come from environment variables. No defaults for
    credentials — they must be explicitly provided.
    """

    model_config = SettingsConfigDict(
        env_prefix="DB_",
        env_file=".env",
        extra="ignore",
    )

    host: str = Field(default="localhost", description="PostgreSQL host")
    port: int = Field(default=5432, description="PostgreSQL port")
    name: str = Field(default="recovery_platform", description="Database name")
    user: str = Field(default="recovery", description="Database user")
    password: str = Field(default="", description="Database password — set via environment")
    pool_size: int = Field(default=10, ge=1, description="Connection pool size")
    max_overflow: int = Field(default=20, ge=0, description="Max pool overflow")
    echo: bool = Field(default=False, description="SQL echo for debugging")

    @property
    def async_url(self) -> str:
        """Async SQLAlchemy connection URL."""
        return (
            f"postgresql+asyncpg://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.name}"
        )

    @property
    def sync_url(self) -> str:
        """Sync SQLAlchemy connection URL (for Alembic migrations)."""
        return (
            f"postgresql+psycopg://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.name}"
        )


class RetrySettings(BaseSettings):
    """Retry counter maximums — all environment-configurable.

    See design.md §7.3, architecture-design.md §7.3.
    """

    model_config = SettingsConfigDict(
        env_prefix="MAX_",
        env_file=".env",
        extra="ignore",
    )

    investigation_attempts: int = Field(default=3, ge=1)
    patch_gen_attempts: int = Field(default=3, ge=1)
    validation_attempts: int = Field(default=3, ge=1)
    rework_attempts: int = Field(default=3, ge=1)
    recovery_attempts: int = Field(default=2, ge=1)


class ProviderSettings(BaseSettings):
    """AI provider configuration.

    Mock provider does not require real credentials.
    """

    model_config = SettingsConfigDict(
        env_prefix="AI_",
        env_file=".env",
        extra="ignore",
    )

    provider: str = Field(default="mock", description="AI provider: mock, openai, or future bedrock")
    openai_api_key: str = Field(default="", description="OpenAI API key — set via environment only")
    openai_model: str = Field(default="gpt-4", description="OpenAI model name")
    openai_timeout: int = Field(default=30, ge=1, description="OpenAI request timeout (seconds)")
    openai_max_retries: int = Field(default=3, ge=0, description="OpenAI client max retries")
    investigation_max_input_bytes: int = Field(
        default=65536,
        ge=256,
        validation_alias="AI_INVESTIGATION_MAX_INPUT_BYTES",
    )
    investigation_max_text_chars: int = Field(
        default=8192,
        ge=32,
        validation_alias="AI_INVESTIGATION_MAX_TEXT_CHARS",
    )
    investigation_max_evidence_items: int = Field(
        default=50,
        ge=0,
        validation_alias="AI_INVESTIGATION_MAX_EVIDENCE_ITEMS",
    )
    investigation_max_nesting_depth: int = Field(
        default=8,
        ge=0,
        validation_alias="AI_INVESTIGATION_MAX_NESTING_DEPTH",
    )
    patch_generation_max_input_bytes: int = Field(
        default=131072,
        ge=256,
        validation_alias="AI_PATCH_GENERATION_MAX_INPUT_BYTES",
    )
    patch_generation_max_output_bytes: int = Field(
        default=65536,
        ge=256,
        validation_alias="AI_PATCH_GENERATION_MAX_OUTPUT_BYTES",
    )


class AppSettings(BaseSettings):
    """Top-level application settings aggregating all config groups."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    # Operating mode — Human-Approved is the default (design.md §6.4).
    execution_mode: str = Field(default="HUMAN_APPROVED")

    # Optional DATABASE_URL override.
    # When set, this URL is used instead of the constructed PostgreSQL URL.
    # Intended for local demonstration without PostgreSQL (e.g. SQLite).
    # Production deployments must leave this unset and configure DB_* variables.
    # Example for local SQLite demo:
    #   DATABASE_URL=sqlite+aiosqlite:///./demo.db
    database_url: str = Field(
        default="",
        description=(
            "Optional full database URL override. "
            "When set, overrides the DB_* PostgreSQL settings. "
            "Use sqlite+aiosqlite:///./demo.db for local demo only. "
            "Leave empty for all PostgreSQL environments."
        ),
    )

    # Service ports
    core_api_port: int = Field(default=8000, ge=1)
    orchestrator_port: int = Field(default=8001, ge=1)
    ai_investigation_port: int = Field(default=8002, ge=1)
    patch_validation_port: int = Field(default=8003, ge=1)

    # Recovery Orchestrator service clients and dedicated service identities.
    core_api_url: str = Field(
        default="http://127.0.0.1:8000",
        validation_alias="CORE_API_URL",
    )
    ai_investigation_url: str = Field(
        default="http://127.0.0.1:8002",
        validation_alias="AI_INVESTIGATION_URL",
    )
    patch_validation_url: str = Field(
        default="http://127.0.0.1:8003",
        validation_alias="PATCH_VALIDATION_URL",
    )
    recovery_orchestrator_url: str = Field(
        default="http://127.0.0.1:8001",
        validation_alias="RECOVERY_ORCHESTRATOR_URL",
    )
    core_api_recovery_orchestrator_credential: str = Field(
        default="",
        validation_alias="CORE_API_KEY_RECOVERY_ORCHESTRATOR",
    )
    ai_investigation_recovery_orchestrator_key: str = Field(
        default="",
        validation_alias="AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR",
    )
    recovery_orchestrator_dispatch_key: str = Field(
        default="",
        validation_alias="RECOVERY_ORCHESTRATOR_DISPATCH_KEY",
    )
    patch_validation_recovery_orchestrator_key: str = Field(
        default="",
        validation_alias="PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR",
    )
    ai_investigation_patch_validation_key: str = Field(
        default="",
        validation_alias="AI_INVESTIGATION_KEY_PATCH_VALIDATION",
    )

    # Workspace
    validation_workspace: str = Field(default="./validation-workspace")
    execution_workspace: str = Field(default="./recovery-workspace")
    # Operator-only source resolver settings. The repository path is never
    # accepted from API callers and must be configured in the trusted resolver.
    validation_source_repository_path: str = Field(
        default="", validation_alias="VALIDATION_SOURCE_REPOSITORY_PATH"
    )
    validation_source_allowlisted_refs: str = Field(
        default="", validation_alias="VALIDATION_SOURCE_ALLOWLISTED_REFS"
    )
    validation_source_snapshot_parent: str = Field(
        default="", validation_alias="VALIDATION_SOURCE_SNAPSHOT_PARENT"
    )
    validation_worker_url: str = Field(
        default="", validation_alias="VALIDATION_WORKER_URL"
    )
    validation_worker_token: str = Field(
        default="", validation_alias="VALIDATION_WORKER_TOKEN"
    )
    validation_worker_timeout_seconds: int = Field(
        default=900, ge=1, le=3600, validation_alias="VALIDATION_WORKER_TIMEOUT_SECONDS"
    )
    # Idempotency retention (architecture-design.md §7.5)
    idempotency_retention_seconds: int = Field(
        default=86400,
        ge=1,
        description=(
            "Seconds an IdempotencyRecord is retained before it may be purged. "
            "IDEMPOTENCY_RETENTION_SECONDS environment variable."
        ),
    )
    # SME 2026 demo file paths (optional, only used when AI_PROVIDER=mock and demo files are configured)
    demo_investigation_output_file: str = Field(
        default="",
        validation_alias="DEMO_INVESTIGATION_OUTPUT_FILE",
        description=(
            "Path to JSON file containing preconfigured InvestigationOutput for demo. "
            "When set and AI_PROVIDER=mock, the mock provider reads structured findings from this file. "
            "Leave empty for normal mock provider behavior."
        ),
    )
    demo_patch_fixed_file: str = Field(
        default="",
        validation_alias="DEMO_PATCH_FIXED_FILE",
        description=(
            "Path to fixed source file for demo patch generation. "
            "When set and AI_PROVIDER=mock, the mock patch provider generates a real unified diff "
            "from buggy→fixed content. Leave empty for normal mock provider behavior."
        ),
    )
    demo_patch_target_path: str = Field(
        default="",
        validation_alias="DEMO_PATCH_TARGET_PATH",
        description=(
            "Relative path of the file to patch in the demo (e.g. 'src/lib/dashboard-data.mjs'). "
            "Required when DEMO_PATCH_FIXED_FILE is set. This path is used in the diff header "
            "and must match the file path in the baseline project."
        ),
    )
    patch_generation_processing_lease_seconds: int = Field(
        default=600,
        ge=1,
        validation_alias="PATCH_GENERATION_PROCESSING_LEASE_SECONDS",
        description=(
            "Minimum lease for a patch-generation owner. Runtime extends it past "
            "the configured provider timeout and retry budget."
        ),
    )

    # Sub-configs
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    retry: RetrySettings = Field(default_factory=RetrySettings)
    provider: ProviderSettings = Field(default_factory=ProviderSettings)

    @property
    def effective_async_url(self) -> str:
        """Return the async database URL to use at runtime.

        When DATABASE_URL is set, it is returned as-is — the caller is
        responsible for supplying a valid async driver URL
        (e.g. sqlite+aiosqlite:///./demo.db).

        When DATABASE_URL is not set, the constructed postgresql+asyncpg
        URL from DatabaseSettings is used (production default).
        """
        return self.database_url if self.database_url else self.db.async_url

    @model_validator(mode="after")
    def validate_provider_credentials(self) -> "AppSettings":
        """Report safely when required credentials are missing.

        Mock provider does not require real AI credentials.
        """
        if self.provider.provider == "openai" and not self.provider.openai_api_key:
            raise ValueError(
                "AI_PROVIDER=openai requires AI_OPENAI_API_KEY to be set. "
                "Use AI_PROVIDER=mock for testing without real credentials."
            )
        worker_url = self.validation_worker_url
        if worker_url:
            try:
                parsed = urlsplit(worker_url)
                valid = (
                    parsed.scheme == "https" and parsed.hostname is not None
                    and parsed.username is None and parsed.password is None
                    and not parsed.query and not parsed.fragment
                )
                if valid:
                    parsed.port
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("VALIDATION_WORKER_URL must be an HTTPS URL without embedded credentials")
        return self


@lru_cache
def get_settings() -> AppSettings:
    """Cached application settings singleton."""
    return AppSettings()
