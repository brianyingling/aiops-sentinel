# Annotations are evaluated lazily: inside this class, `list` names the list() method, not the builtin.
from __future__ import annotations

from sqlalchemy import select

from ..database.models import Application, Environment, Service
from ..tenants.permissions import Permission
from .base import TenantService
from .errors import ConflictError, NotFoundError
from .project import ProjectService


class ApplicationService(TenantService):
    def create(self, project_id: str, name: str, environment: Environment) -> Application:
        self._require(Permission.MANAGE_RESOURCES)
        # Raises NotFoundError if the project is missing or belongs to another organization.
        ProjectService(self.db, self.ctx).get(project_id)
        if self.find(name):
            raise ConflictError("Application name already exists in this tenant")
        row = Application(tenant_id=self.tenant_id, project_id=project_id, name=name, environment=environment)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def find(self, name: str) -> Application | None:
        self._require(Permission.READ)
        return self.db.scalar(
            select(Application).where(Application.tenant_id == self.tenant_id, Application.name == name)
        )

    def get(self, application_id: str) -> Application:
        self._require(Permission.READ)
        row = self.db.scalar(
            select(Application).where(Application.id == application_id, Application.tenant_id == self.tenant_id)
        )
        if not row:
            raise NotFoundError("Application not found")
        return row

    def list(self, limit: int, offset: int, project_id: str | None = None) -> tuple[list[Application], int]:
        self._require(Permission.READ)
        stmt = select(Application).where(Application.tenant_id == self.tenant_id)
        if project_id is not None:
            stmt = stmt.where(Application.project_id == project_id)
        # id breaks created_at ties so pages don't overlap or skip rows.
        stmt = stmt.order_by(Application.created_at.desc(), Application.id.desc())
        return self._paginate(stmt, limit, offset)

    # Services are components of one application, so they're managed here.

    def create_service(self, application_id: str, name: str) -> Service:
        self._require(Permission.MANAGE_RESOURCES)
        self.get(application_id)
        exists = self.db.scalar(
            select(Service.id).where(Service.application_id == application_id, Service.name == name)
        )
        if exists:
            raise ConflictError("Service name already exists in this application")
        row = Service(tenant_id=self.tenant_id, application_id=application_id, name=name)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def list_services(self, application_id: str, limit: int, offset: int) -> tuple[list[Service], int]:
        self._require(Permission.READ)
        self.get(application_id)
        stmt = (
            select(Service)
            .where(Service.tenant_id == self.tenant_id, Service.application_id == application_id)
            .order_by(Service.created_at.desc(), Service.id.desc())
        )
        return self._paginate(stmt, limit, offset)
