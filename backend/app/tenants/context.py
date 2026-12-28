from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends

from .identity import get_tenant_id


@dataclass(frozen=True)
class RequestContext:
    tenant_id: str
    actor: str


def get_context(tenant_id: str = Depends(get_tenant_id)) -> RequestContext:
    # Replace the actor with the authenticated subject claim once auth is in place.
    return RequestContext(tenant_id=tenant_id, actor="development-user")


Context = Annotated[RequestContext, Depends(get_context)]
