from fastapi import APIRouter

from ..schemas import EvidenceCreate, IncidentCreate, IncidentOut, Page
from .deps import IncidentServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.post("")
def create_incident(payload: IncidentCreate, service: IncidentServiceDep):
    row = service.create(payload.application_id, payload.title, payload.severity)
    return {"id": row.id, "title": row.title, "status": row.status, "severity": row.severity}


@router.get("", response_model=Page[IncidentOut])
def list_incidents(page: Pagination, service: IncidentServiceDep):
    items, total = service.list(page.limit, page.offset)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{incident_id}", response_model=IncidentOut)
def get_incident(incident_id: str, service: IncidentServiceDep):
    return service.get(incident_id)


@router.post("/{incident_id}/evidence")
def add_evidence(incident_id: str, payload: EvidenceCreate, service: IncidentServiceDep):
    row = service.add_evidence(incident_id, payload.evidence_type, payload.summary, payload.source_ref)
    return {"id": row.id, "incident_id": row.incident_id}
