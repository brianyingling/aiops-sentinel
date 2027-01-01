"""Request identity types. Kept free of service imports so services can depend on them."""

from dataclasses import dataclass, field

from ..database.models import Role
from .permissions import Permission, has_permission


@dataclass(frozen=True)
class UserContext:
    """An authenticated user, not yet acting in any organization."""

    user_id: str


@dataclass(frozen=True)
class RequestContext:
    """An authenticated user acting in one organization they belong to."""

    user_id: str
    organization_id: str
    role: Role

    @property
    def tenant_id(self) -> str:
        # The organization is the tenant boundary; services filter on tenant_id.
        return self.organization_id

    @property
    def actor(self) -> str:
        return self.user_id

    def allows(self, permission: Permission) -> bool:
        return has_permission(self.role, permission)

    def denial(self) -> str:
        return f"Your role ({self.role.value}) does not allow this action"


@dataclass(frozen=True)
class SystemContext:
    """A background process acting in one organization, e.g. the detection worker.

    It holds an explicit permission set instead of a role. Only background entry points build one
    (app/detection/worker.py); request handling never does, and tests/test_detection_worker.py
    checks that no API module refers to it. Services still filter every query by `tenant_id`.
    """

    tenant_id: str
    actor: str
    permissions: frozenset[Permission] = field(default_factory=frozenset)

    @classmethod
    def detector(cls, tenant_id: str) -> "SystemContext":
        """The detection worker: reads the registry and records alerts, nothing else."""
        return cls(tenant_id, "system:detector", frozenset({Permission.READ, Permission.RECORD_DETECTIONS}))

    def allows(self, permission: Permission) -> bool:
        return permission in self.permissions

    def denial(self) -> str:
        return f"{self.actor} may not perform this action"
