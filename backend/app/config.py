from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./sentinel.db"
    app_secret: str = "dev-only-change-me"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
