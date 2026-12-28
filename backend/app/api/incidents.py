from fastapi import APIRouter

from ..database.models import Incident
from ..schemas import EvidenceCreate, IncidentCreate
from ..tenants.context import Context
from .deps import IncidentServiceDep

router = APIRouter(prefix="/incidents", tags=["incidents"])


def _incident_out(row: Incident) -> dict:
    return {
        "id": row.id,
        "application_id": row.application_id,
        "title": row.title,
        "severity": row.severity,
        "status": row.status,
    }


@router.post("")
def create_incident(payload: IncidentCreate, ctx: Context, service: IncidentServiceDep):
    row = service.create(ctx.tenant_id, payload.application_id, payload.title, payload.severity)
    return {"id": row.id, "title": row.title, "status": row.status, "severity": row.severity}


@router.get("")
def list_incidents(ctx: Context, service: IncidentServiceDep):
    return [_incident_out(r) for r in service.list(ctx.tenant_id)]


@router.get("/{incident_id}")
def get_incident(incident_id: str, ctx: Context, service: IncidentServiceDep):
    return _incident_out(service.get(ctx.tenant_id, incident_id))


@router.post("/{incident_id}/evidence")
def add_evidence(incident_id: str, payload: EvidenceCreate, ctx: Context, service: IncidentServiceDep):
    row = service.add_evidence(ctx.tenant_id, incident_id, payload.evidence_type, payload.summary, payload.source_ref)
    return {"id": row.id, "incident_id": row.incident_id}
