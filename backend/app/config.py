from functools import lru_cache
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SupportSphere ITSM"
    environment: str = "development"

    db_backend: str = "sqlite"  # sqlite | postgresql | mongodb
    sqlite_path: str = "./itsm.db"
    postgres_uri: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/supportsphere"
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_database: str = "supportsphere"

    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    refresh_token_days: int = 7

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    ai_provider: str = "mock"  # mock | openai | anthropic
    ai_api_key: Optional[str] = None
    ai_model: str = "gpt-4o-mini"
    anthropic_model: str = "claude-3-5-haiku-latest"
    openai_base_url: str = "https://api.openai.com/v1"
    ai_timeout_seconds: int = 20
    ai_triage_enabled: bool = True
    ai_summarize_enabled: bool = True
    ai_suggest_kb_enabled: bool = True
    ai_draft_reply_enabled: bool = True
    ai_assistant_enabled: bool = True

    sla_tick_seconds: int = 30
    job_tick_seconds: int = 15
    rate_limit_per_minute: int = 0  # 0 disables rate limiting
    seed_demo_data: bool = True
    attachment_dir: str = "./attachments"
    attachment_storage_backend: str = "local"  # local | s3
    s3_bucket: str | None = None
    s3_prefix: str = "attachments"
    s3_endpoint_url: str | None = None
    aws_region: str = "us-east-1"

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "supportsphere@example.com"
    smtp_use_tls: bool = True
    webhook_timeout_seconds: int = 8

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
