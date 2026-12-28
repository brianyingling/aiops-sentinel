from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from ..database.models import Role
from ..database.session import get_db
from ..services import OrganizationService, UserService
from .identity import get_authenticated_subject, get_organization_id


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


def get_user_context(subject: str = Depends(get_authenticated_subject), db: Session = Depends(get_db)) -> UserContext:
    return UserContext(user_id=UserService(db).get_or_create(subject).id)


def get_context(
    user: UserContext = Depends(get_user_context),
    organization_id: str = Depends(get_organization_id),
    db: Session = Depends(get_db),
) -> RequestContext:
    # Raises NotFoundError (404) for non-members, so other tenants' organization ids can't be probed.
    membership = OrganizationService(db).get_membership(user.user_id, organization_id)
    return RequestContext(user_id=user.user_id, organization_id=organization_id, role=membership.role)


UserCtx = Annotated[UserContext, Depends(get_user_context)]
Context = Annotated[RequestContext, Depends(get_context)]
