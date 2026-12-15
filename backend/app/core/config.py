"""Environment-based configuration. Secrets are read from the environment / .env only."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    # text | json (json = one object per line, for Cloud Logging). Empty = json in production, else text.
    log_format: str = ""
    # Directory of the built SPA (frontend/dist). When set, the API also serves the web app (same origin).
    frontend_dist_dir: str = ""
    # Number of trusted reverse proxies in front of the API that append to X-Forwarded-For. 0 (default):
    # use the socket peer. Cloud Run: 1 (Google's front end appends the real client address last).
    # Never trust the left-most entry: the client controls it.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    admin_api_key: SecretStr | None = None
    # Public base URL of the web app, used to build invitation / reset links (e.g. https://aeip-xyz.a.run.app).
    public_base_url: str = "http://localhost:5173"

    # --- Authentication (server-side sessions in an HttpOnly cookie) ---
    session_idle_minutes: int = Field(default=30, ge=5, le=24 * 60)
    session_absolute_hours: int = Field(default=12, ge=1, le=24 * 7)
    # None = Secure cookies outside development/test (always on in production).
    session_cookie_secure: bool | None = None
    login_max_failures: int = Field(default=5, ge=3, le=20)
    login_lockout_minutes: int = Field(default=15, ge=1, le=24 * 60)
    password_min_length: int = Field(default=12, ge=10, le=64)
    # 0 = no forced periodic expiry (NIST SP 800-63B advises against it); >0 forces a change after N days.
    password_max_age_days: int = Field(default=0, ge=0, le=3650)
    account_token_ttl_minutes: int = Field(default=60 * 24, ge=10, le=60 * 24 * 7)

    # --- Request rate limits (per client IP, per instance; 0 disables) ---
    rate_limit_per_minute: int = Field(default=300, ge=0, le=100_000)
    login_rate_limit_per_minute: int = Field(default=10, ge=0, le=1000)

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "aeip"
    postgres_user: str = "aeip"
    # Owner role (migrations, pipeline, dbt). Optional for an API that runs with APP_DB_USER only.
    postgres_password: SecretStr | None = None
    # Least-privilege runtime role for the API (DML on its own ops tables, SELECT elsewhere, no DDL).
    # Empty = the API uses the owner role (v1.0 behaviour; local development).
    app_db_user: str = ""
    app_db_password: SecretStr | None = None
    # Connection pool of the API engine (per process). Cloud SQL / PostgreSQL max_connections must cover
    # instances x (pool + overflow) + pipeline + admin connections.
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout_s: int = Field(default=10, ge=1, le=120)
    db_pool_recycle_s: int = Field(default=1800, ge=60, le=86400)
    # libpq sslmode for every engine (disable | prefer | require | verify-full). Empty = libpq default.
    postgres_sslmode: str = ""
    # With sslmode=verify-full: CA bundle path, or "system" for the OS trust store (libpq >= 16). Neon: system.
    postgres_sslrootcert: str = ""

    readonly_db_user: str = "aeip_readonly"
    readonly_db_password: SecretStr  # required: from environment / .env

    gemini_api_key: SecretStr | None = None
    # Exact API identifier, verified with models.list (AI Studio label "Gemini 3.5 Flash-Lite").
    gemini_model: str = "gemini-3.5-flash-lite"
    # API base URL. Only HTTPS, or a loopback mock (http://127.0.0.1:…) used by load tests, is accepted.
    gemini_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_timeout_seconds: int = Field(default=45, ge=5, le=120)
    gemini_max_output_tokens: int = Field(default=2048, ge=256, le=16384)
    ai_query_timeout_seconds: int = Field(default=10, ge=1, le=60)
    ai_max_result_rows: int = Field(default=500, ge=1, le=5000)
    # AEIP's own request accounting (not Google's quota readings). Kept below the observed free-tier
    # limits of the AEIP AI Studio project (15 RPM / 500 RPD for Gemini 3.5 Flash-Lite).
    ai_daily_request_budget: int = Field(default=400, ge=0, le=100_000)
    ai_max_requests_per_minute: int = Field(default=10, ge=0, le=1000)
    ai_cache_ttl_hours: float = Field(default=24, ge=0, le=24 * 30)
    ai_max_repair_attempts: int = Field(default=1, ge=0, le=2)
    ai_max_prompt_chars: int = Field(default=60_000, ge=5_000, le=400_000)
    # Reliability: bounded retries of transient provider failures (each attempt counts against the budget).
    ai_max_retries: int = Field(default=2, ge=0, le=4)
    ai_retry_base_delay_s: float = Field(default=1.0, ge=0.1, le=10)
    ai_retry_max_delay_s: float = Field(default=8.0, ge=0.5, le=60)
    # A 429 asking to wait longer than this is not retried: AEIP sets a cooldown instead.
    ai_retry_after_max_s: float = Field(default=10.0, ge=0, le=60)
    # Total time for one AI request including retries; no retry starts that could not finish in time.
    ai_request_deadline_s: float = Field(default=90.0, ge=10, le=300)
    # Circuit breaker: after N consecutive outage failures within the window, stop calling for open_s.
    ai_breaker_failure_threshold: int = Field(default=5, ge=2, le=50)
    ai_breaker_window_s: int = Field(default=300, ge=30, le=3600)
    ai_breaker_open_s: int = Field(default=60, ge=10, le=3600)

    # Also write generated reports to REPORTS_DIR (the database copy is always kept). Off on hosts with an
    # ephemeral filesystem.
    reports_write_files: bool = True
    report_storage_bytes: int = Field(default=64 * 1024**2, ge=1)
    report_max_count: int = Field(default=500, ge=1)
    require_published_warehouse: bool = False
    reuse_database_roles: bool = False

    def validate_web_runtime(self) -> None:
        from urllib.parse import urlsplit
        if not self.is_production:
            return
        names = {s.strip().lower() for s in (self.postgres_user, self.app_db_user, self.readonly_db_user)}
        if len(names) != 3 or "" in names or not self.app_db_password or not self.app_db_password.get_secret_value():
            raise ValueError("Production requires distinct database roles and runtime credentials")
        if self.require_published_warehouse and (self.postgres_sslmode != "verify-full" or not self.postgres_sslrootcert
                                                  or "-pooler." not in self.postgres_host):
            raise ValueError("Hosted runtime requires a verified TLS pooler")
        if self.owner_credentials_available:
            raise ValueError("Do not supply owner credentials to the production web server")
        url = urlsplit(self.public_base_url)
        if (url.scheme != "https" or not url.hostname or url.hostname in {"localhost", "127.0.0.1", "::1"}
                or url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}):
            raise ValueError("Set PUBLIC_BASE_URL to the public HTTPS origin")


    # In-process cache of KPI and root-cause results, keyed by warehouse build; 0 disables.
    analytics_cache_ttl_s: int = Field(default=900, ge=0, le=86400)

    data_seed: int = 42
    data_scale: float = 1.0
    # Last day of the synthetic history. Empty = the date on which the data is generated.
    data_end_date: date | None = None
    data_history_years: int = Field(default=4, ge=2, le=10)
    use_holiday_api: bool = True

    @field_validator("gemini_base_url")
    @classmethod
    def _safe_gemini_url(cls, v: str) -> str:
        from urllib.parse import urlparse

        u = urlparse(v.strip())
        loopback = u.hostname in ("127.0.0.1", "localhost", "::1")
        if u.scheme != "https" and not (u.scheme == "http" and loopback):
            raise ValueError("GEMINI_BASE_URL must use https (plain http is allowed only for a loopback mock)")
        return v.strip().rstrip("/")

    @field_validator("data_end_date", mode="before")
    @classmethod
    def _empty_date_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @property
    def data_reference_date(self) -> date:
        return self.data_end_date or date.today()

    @property
    def cookie_secure(self) -> bool:
        if self.session_cookie_secure is not None and self.app_env not in ("production",):
            return self.session_cookie_secure
        return self.app_env not in ("development", "test")

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value().strip())

    def _url(self, user: str, password: SecretStr | None, database: str | None = None) -> URL:
        query = {"sslmode": self.postgres_sslmode} if self.postgres_sslmode else {}
        if self.postgres_sslrootcert:
            query["sslrootcert"] = self.postgres_sslrootcert
        socket_dir = self.postgres_host.startswith("/")  # e.g. Cloud Run's /cloudsql/PROJECT:REGION:INSTANCE
        if socket_dir:
            query["host"] = self.postgres_host
        return URL.create(
            "postgresql+psycopg",
            username=user,
            password=password.get_secret_value() if password else None,
            host=None if socket_dir else self.postgres_host,
            port=None if socket_dir else self.postgres_port,
            database=database or self.postgres_db,
            query=query,
        )

    @property
    def database_url(self) -> URL:
        return self._url(self.postgres_user, self.postgres_password)

    @property
    def uses_runtime_role(self) -> bool:
        return bool(self.app_db_user.strip())

    @property
    def app_database_url(self) -> URL:
        if self.uses_runtime_role:
            return self._url(self.app_db_user, self.app_db_password)
        return self.database_url

    @property
    def owner_credentials_available(self) -> bool:
        return self.postgres_password is not None and bool(self.postgres_password.get_secret_value())

    @property
    def readonly_database_url(self) -> URL:
        return self._url(self.readonly_db_user, self.readonly_db_password)

    # Filesystem locations
    @property
    def generated_data_dir(self) -> Path:
        return PROJECT_ROOT / "data" / "generated"

    @property
    def seeds_dir(self) -> Path:
        return PROJECT_ROOT / "data" / "seeds"

    @property
    def reports_dir(self) -> Path:
        return PROJECT_ROOT / "data" / "reports"

    @property
    def model_dir(self) -> Path:
        return PROJECT_ROOT / "models"

    @property
    def dbt_dir(self) -> Path:
        return PROJECT_ROOT / "dbt"

    @property
    def sql_dir(self) -> Path:
        return PROJECT_ROOT / "sql"


@lru_cache
def get_settings() -> Settings:
    return Settings()
