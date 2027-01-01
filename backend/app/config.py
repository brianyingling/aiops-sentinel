from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Fails closed: anything that must never run outside local development (e.g. the dev seed)
    # checks for "development", so an unset APP_ENV is treated as production.
    app_env: Literal["development", "test", "staging", "production"] = "production"
    database_url: str = "sqlite:///./sentinel.db"
    app_secret: str = "dev-only-change-me"
    # Detection worker (app/detection/worker.py).
    prometheus_url: str = "http://localhost:9090"
    detection_interval_seconds: int = 60
    # How long after each interval boundary a cycle runs, so the last minute has been exported
    # (every 10s) and scraped (every 15s) before it is judged.
    detection_delay_seconds: int = 20
    # Where a person's browser reaches Grafana and Prometheus, for the telemetry links in alert
    # responses. Not the in-cluster addresses (http://prometheus:9090) the worker queries.
    grafana_public_url: str = "http://localhost:3000"
    prometheus_public_url: str = "http://localhost:9090"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
