from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from ..database.session import get_db
from ..services import OrganizationService, UserService
from .identity import get_authenticated_subject, get_organization_id
from .models import RequestContext, UserContext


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
