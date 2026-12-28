from sqlalchemy import select

from ..database.models import Project
from ..tenants.permissions import Permission
from .base import TenantService
from .errors import ConflictError, NotFoundError


class ProjectService(TenantService):
    def create(self, name: str) -> Project:
        self._require(Permission.MANAGE_RESOURCES)
        if self.db.scalar(select(Project.id).where(Project.tenant_id == self.tenant_id, Project.name == name)):
            raise ConflictError("Project name already exists in this organization")
        row = Project(tenant_id=self.tenant_id, name=name)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def get(self, project_id: str) -> Project:
        self._require(Permission.READ)
        row = self.db.scalar(select(Project).where(Project.id == project_id, Project.tenant_id == self.tenant_id))
        if not row:
            raise NotFoundError("Project not found")
        return row

    def list(self, limit: int, offset: int) -> tuple[list[Project], int]:
        self._require(Permission.READ)
        stmt = (
            select(Project)
            .where(Project.tenant_id == self.tenant_id)
            .order_by(Project.created_at.desc(), Project.id.desc())
        )
        return self._paginate(stmt, limit, offset)
