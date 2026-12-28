# context.py
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from .db import get_db
from .tenant import get_tenant_id


@dataclass(frozen=True)
class RequestContext:
    tenant_id: str
    actor: str
    db: Session


def get_context(tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)):
    return RequestContext(tenant_id=tenant_id, actor="development-user", db=db)


Context = Annotated[RequestContext, Depends(get_context)]
