from functools import lru_cache
from typing import Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = Field(..., alias="BOT_TOKEN")
    owner_id: int = Field(..., alias="OWNER_ID")
    database_url: str = Field(
        default="sqlite+aiosqlite:///escrow.db",
        alias="DATABASE_URL",
    )
    mongo_uri: Optional[str] = Field(default=None, alias="MONGO_URI")
    redis_url: Optional[str] = Field(
        default=None,
        alias="REDIS_URL",
    )
    default_admin_group_id: Optional[int] = Field(
        default=None, alias="DEFAULT_ADMIN_GROUP_ID"
    )
    default_bot_name: str = Field(default="Elite Escrow", alias="DEFAULT_BOT_NAME")
    default_support_username: Optional[str] = Field(
        default=None, alias="DEFAULT_SUPPORT_USERNAME"
    )
    default_currency: str = Field(default="INR", alias="DEFAULT_CURRENCY")
    default_fee_percent: float = Field(default=5.0, alias="DEFAULT_FEE_PERCENT")
    auto_cancel_minutes: int = Field(default=60, alias="AUTO_CANCEL_MINUTES")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    throttle_rate_seconds: float = Field(default=0.7, alias="THROTTLE_RATE_SECONDS")
    broadcast_batch_delay: float = Field(default=0.05, alias="BROADCAST_BATCH_DELAY")
    db_echo: bool = Field(default=False, alias="DB_ECHO")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
