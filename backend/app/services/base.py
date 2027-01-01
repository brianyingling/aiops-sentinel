from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from ..tenants.models import RequestContext, SystemContext
from ..tenants.permissions import Permission
from .errors import ForbiddenError


class BaseService:
    def __init__(self, db: Session):
        self.db = db

    def _paginate(self, stmt: Select, limit: int, offset: int) -> tuple[list[Any], int]:
        """Return one page of `stmt` plus the total row count. `stmt` must have a stable order_by."""
        total = self.db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        items = list(self.db.scalars(stmt.limit(limit).offset(offset)))
        return items, total or 0

    def _paginate_rows(self, stmt: Select, limit: int, offset: int) -> tuple[list[Any], int]:
        """Like _paginate, for statements selecting several columns: items are row tuples."""
        total = self.db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        items = [tuple(row) for row in self.db.execute(stmt.limit(limit).offset(offset))]
        return items, total or 0


class TenantService(BaseService):
    """A service acting for one caller in one organization.

    The tenant always comes from the caller's context, never from arguments, and every public
    method must call `self._require(...)` before touching data. The context is a member's
    RequestContext or, for background work, a SystemContext with an explicit permission set.
    """

    def __init__(self, db: Session, ctx: RequestContext | SystemContext):
        super().__init__(db)
        self.ctx = ctx

    @property
    def tenant_id(self) -> str:
        return self.ctx.tenant_id

    def _require(self, permission: Permission) -> None:
        if not self.ctx.allows(permission):
            raise ForbiddenError(self.ctx.denial())
