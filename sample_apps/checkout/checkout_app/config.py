"""Settings, read from environment variables.

One image runs either service; ROLE picks which. The service identity (``service.name``,
``service.version``, ``deployment.environment``) is attached to every span, metric and log.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum

from checkout_app import __version__


class Role(StrEnum):
    CHECKOUT = "checkout"
    INVENTORY = "inventory"


# The same values Sentinel accepts for an application's environment.
ENVIRONMENTS = ("production", "staging", "development")


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    role: Role
    service_name: str
    service_version: str = __version__
    deployment_environment: str = "development"
    inventory_url: str = "http://inventory-api:8000"
    # Exposes POST /chaos. Local development only: never enable it where the service is reachable.
    chaos_enabled: bool = False

    def __post_init__(self) -> None:
        if self.deployment_environment not in ENVIRONMENTS:
            raise ValueError(
                f"DEPLOYMENT_ENVIRONMENT must be one of {', '.join(ENVIRONMENTS)}, got {self.deployment_environment!r}"
            )

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        raw_role = env.get("ROLE", "")
        try:
            role = Role(raw_role)
        except ValueError:
            raise ValueError(f"ROLE must be one of {', '.join(Role)}, got {raw_role!r}") from None
        return cls(
            role=role,
            service_name=env.get("SERVICE_NAME") or f"{role}-api",
            service_version=env.get("SERVICE_VERSION") or __version__,
            deployment_environment=env.get("DEPLOYMENT_ENVIRONMENT") or "development",
            inventory_url=env.get("INVENTORY_URL") or cls.inventory_url,
            chaos_enabled=_flag(env.get("CHAOS_ENABLED")),
        )
