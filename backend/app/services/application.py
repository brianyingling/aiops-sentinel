# Annotations are evaluated lazily: inside this class, `list` names the list() method, not the builtin.
from __future__ import annotations

from sqlalchemy import select

from ..database.models import Application, Service
from .base import BaseService
from .errors import ConflictError, NotFoundError
from .project import ProjectService


class ApplicationService(BaseService):
    def create(self, tenant_id: str, project_id: str, name: str, environment: str) -> Application:
        # Raises NotFoundError if the project is missing or belongs to another organization.
        ProjectService(self.db).get(tenant_id, project_id)
        if self.find(tenant_id, name):
            raise ConflictError("Application name already exists in this tenant")
        row = Application(tenant_id=tenant_id, project_id=project_id, name=name, environment=environment)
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

    def list(
        self, tenant_id: str, limit: int, offset: int, project_id: str | None = None
    ) -> tuple[list[Application], int]:
        stmt = select(Application).where(Application.tenant_id == tenant_id)
        if project_id is not None:
            stmt = stmt.where(Application.project_id == project_id)
        # id breaks created_at ties so pages don't overlap or skip rows.
        stmt = stmt.order_by(Application.created_at.desc(), Application.id.desc())
        return self._paginate(stmt, limit, offset)

    # Services are components of one application, so they're managed here.

    def create_service(self, tenant_id: str, application_id: str, name: str) -> Service:
        self.get(tenant_id, application_id)
        exists = self.db.scalar(
            select(Service.id).where(Service.application_id == application_id, Service.name == name)
        )
        if exists:
            raise ConflictError("Service name already exists in this application")
        row = Service(tenant_id=tenant_id, application_id=application_id, name=name)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def list_services(self, tenant_id: str, application_id: str, limit: int, offset: int) -> tuple[list[Service], int]:
        self.get(tenant_id, application_id)
        stmt = (
            select(Service)
            .where(Service.tenant_id == tenant_id, Service.application_id == application_id)
            .order_by(Service.created_at.desc(), Service.id.desc())
        )
        return self._paginate(stmt, limit, offset)
