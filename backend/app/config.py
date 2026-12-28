from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Fails closed: anything that must never run outside local development (e.g. the dev seed)
    # checks for "development", so an unset APP_ENV is treated as production.
    app_env: Literal["development", "test", "staging", "production"] = "production"
    database_url: str = "sqlite:///./sentinel.db"
    app_secret: str = "dev-only-change-me"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
