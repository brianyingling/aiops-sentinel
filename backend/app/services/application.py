from sqlalchemy import select

from ..models import Application
from .base import BaseService


class ApplicationService(BaseService):
    def create(self, tenant_id, name, environment):
        row = Application(tenant_id=tenant_id, name=name, environment=environment)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def find(self, tenant_id, name):
        return self.db.scalar(select(Application).where(Application.tenant_id == tenant_id, Application.name == name))

    def get(self, tenant_id, application_id):
        return self.db.scalar(
            select(Application).where(Application.id == application_id, Application.tenant_id == tenant_id)
        )

    def list(self, tenant_id):
        return self.db.scalars(
            select(Application).where(Application.tenant_id == tenant_id).order_by(Application.created_at.desc())
        )
