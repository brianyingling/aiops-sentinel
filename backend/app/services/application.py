from sqlalchemy import select

from ..database.models import Application
from .base import BaseService
from .errors import ConflictError, NotFoundError


class ApplicationService(BaseService):
    def create(self, tenant_id: str, name: str, environment: str) -> Application:
        if self.find(tenant_id, name):
            raise ConflictError("Application name already exists in this tenant")
        row = Application(tenant_id=tenant_id, name=name, environment=environment)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def find(self, tenant_id: str, name: str) -> Application | None:
        return self.db.scalar(select(Application).where(Application.tenant_id == tenant_id, Application.name == name))

    def get(self, tenant_id: str, application_id: str) -> Application:
        row = self.db.scalar(
            select(Application).where(Application.id == application_id, Application.tenant_id == tenant_id)
        )
        if not row:
            raise NotFoundError("Application not found")
        return row

    def list(self, tenant_id: str, limit: int, offset: int) -> tuple[list[Application], int]:
        # id breaks created_at ties so pages don't overlap or skip rows.
        stmt = (
            select(Application)
            .where(Application.tenant_id == tenant_id)
            .order_by(Application.created_at.desc(), Application.id.desc())
        )
        return self._paginate(stmt, limit, offset)
