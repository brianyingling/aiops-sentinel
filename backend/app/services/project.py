from sqlalchemy import select

from ..database.models import Project
from .base import BaseService
from .errors import ConflictError, NotFoundError


class ProjectService(BaseService):
    def create(self, tenant_id: str, name: str) -> Project:
        if self.db.scalar(select(Project.id).where(Project.tenant_id == tenant_id, Project.name == name)):
            raise ConflictError("Project name already exists in this organization")
        row = Project(tenant_id=tenant_id, name=name)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def get(self, tenant_id: str, project_id: str) -> Project:
        row = self.db.scalar(select(Project).where(Project.id == project_id, Project.tenant_id == tenant_id))
        if not row:
            raise NotFoundError("Project not found")
        return row

    def list(self, tenant_id: str, limit: int, offset: int) -> tuple[list[Project], int]:
        stmt = (
            select(Project).where(Project.tenant_id == tenant_id).order_by(Project.created_at.desc(), Project.id.desc())
        )
        return self._paginate(stmt, limit, offset)
