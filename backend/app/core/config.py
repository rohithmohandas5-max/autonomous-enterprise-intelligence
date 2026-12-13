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
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    admin_api_key: SecretStr | None = None

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "aeip"
    postgres_user: str = "aeip"
    postgres_password: SecretStr  # required: from environment / .env

    readonly_db_user: str = "aeip_readonly"
    readonly_db_password: SecretStr  # required: from environment / .env

    gemini_api_key: SecretStr | None = None
    # Exact API identifier, verified with models.list (AI Studio label "Gemini 3.5 Flash-Lite").
    gemini_model: str = "gemini-3.5-flash-lite"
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

    data_seed: int = 42
    data_scale: float = 1.0
    # Last day of the synthetic history. Empty = the date on which the data is generated.
    data_end_date: date | None = None
    data_history_years: int = Field(default=4, ge=2, le=10)
    use_holiday_api: bool = True

    @field_validator("data_end_date", mode="before")
    @classmethod
    def _empty_date_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @property
    def data_reference_date(self) -> date:
        return self.data_end_date or date.today()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value().strip())

    def _url(self, user: str, password: SecretStr, database: str | None = None) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=user,
            password=password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=database or self.postgres_db,
        )

    @property
    def database_url(self) -> URL:
        return self._url(self.postgres_user, self.postgres_password)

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
