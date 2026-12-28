from typing import Any

from sqlalchemy import select

from ..database.models import Evidence, Incident
from ..tenants.permissions import Permission
from .application import ApplicationService
from .base import TenantService
from .errors import NotFoundError


class IncidentService(TenantService):
    def create(self, application_id: str, title: str, severity: str) -> Incident:
        self._require(Permission.MANAGE_INCIDENTS)
        # Raises NotFoundError if the application is missing or belongs to another tenant.
        ApplicationService(self.db, self.ctx).get(application_id)
        row = Incident(tenant_id=self.tenant_id, application_id=application_id, title=title, severity=severity)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def get(self, incident_id: str) -> Incident:
        self._require(Permission.READ)
        row = self.db.scalar(select(Incident).where(Incident.id == incident_id, Incident.tenant_id == self.tenant_id))
        if not row:
            raise NotFoundError("Incident not found")
        return row

    def list(self, limit: int, offset: int) -> tuple[list[Incident], int]:
        self._require(Permission.READ)
        # id breaks created_at ties so pages don't overlap or skip rows.
        stmt = (
            select(Incident)
            .where(Incident.tenant_id == self.tenant_id)
            .order_by(Incident.created_at.desc(), Incident.id.desc())
        )
        return self._paginate(stmt, limit, offset)

    def add_evidence(self, incident_id: str, evidence_type: str, summary: str, source_ref: dict[str, Any]) -> Evidence:
        self._require(Permission.MANAGE_INCIDENTS)
        self.get(incident_id)
        row = Evidence(
            tenant_id=self.tenant_id,
            incident_id=incident_id,
            evidence_type=evidence_type,
            summary=summary,
            source_ref=source_ref,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row
