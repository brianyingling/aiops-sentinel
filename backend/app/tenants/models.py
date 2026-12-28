"""Request identity types. Kept free of service imports so services can depend on them."""

from dataclasses import dataclass

from ..database.models import Role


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
