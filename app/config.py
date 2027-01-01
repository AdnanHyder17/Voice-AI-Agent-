"""Application settings, read from environment variables (and .env locally)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/patients.db"
    public_base_url: str = ""
    vapi_api_key: str = ""
    vapi_webhook_secret: str = ""
    log_level: str = "INFO"
    seed_data: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
