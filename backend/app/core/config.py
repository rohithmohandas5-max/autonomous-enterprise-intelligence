"""Environment-based configuration. Secrets are read from the environment / .env only."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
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
    gemini_model: str = "gemini-2.5-flash"
    ai_query_timeout_seconds: int = Field(default=10, ge=1, le=60)
    ai_max_result_rows: int = Field(default=500, ge=1, le=5000)

    data_seed: int = 42
    data_scale: float = 1.0
    use_holiday_api: bool = True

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
