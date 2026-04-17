from functools import lru_cache
from typing import Literal

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "payments-service"
    app_env: Literal["local", "dev", "staging", "prod"] = "local"
    log_level: str = "INFO"

    api_key: str = Field(min_length=8)
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "payments"
    postgres_user: str = "payments"
    postgres_password: str = "payments"

    rabbitmq_host: str = "rabbitmq"
    rabbitmq_port: int = 5672
    rabbitmq_user: str = "guest"
    rabbitmq_password: str = "guest"
    rabbitmq_vhost: str = "/"

    payment_min_delay_sec: float = 2.0
    payment_max_delay_sec: float = 5.0
    payment_success_rate: float = 0.9

    outbox_poll_interval_sec: float = 1.0
    outbox_batch_size: int = 50

    webhook_timeout_sec: float = 5.0
    webhook_max_attempts: int = 3
    webhook_backoff_base_sec: float = 1.0
    webhook_backoff_max_sec: float = 30.0

    consumer_max_attempts: int = 3

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        """SQLAlchemy async DSN (asyncpg driver)."""
        from urllib.parse import quote_plus

        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password)
        return (
            f"postgresql+asyncpg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def rabbitmq_url(self) -> str:
        from urllib.parse import quote_plus

        user = quote_plus(self.rabbitmq_user)
        password = quote_plus(self.rabbitmq_password)
        vhost = self.rabbitmq_vhost.lstrip("/")
        return (
            f"amqp://{user}:{password}"
            f"@{self.rabbitmq_host}:{self.rabbitmq_port}/{vhost}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
