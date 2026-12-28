from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Base, engine, get_db
from .models import Application, Evidence, Incident, RemediationAction
from .schemas import ApplicationCreate, ApplicationOut, ApprovalDecision, EvidenceCreate, IncidentCreate
from .services.application import ApplicationService
from .tenant import get_tenant_id

Base.metadata.create_all(bind=engine)  # Use Alembic migrations outside this starter.

app = FastAPI(title="AIOps Sentinel API", version="0.1.0")


def get_application_service(db: Session = Depends(get_db)) -> ApplicationService:
    return ApplicationService(db)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/api/v1/applications", response_model=ApplicationOut)
def create_application(
    payload: ApplicationCreate,
    tenant_id: str = Depends(get_tenant_id),
    application_service: ApplicationService = Depends(get_application_service),
):
    existing = application_service.find(tenant_id, payload.name)
    if existing:
        raise HTTPException(409, "Application name already exists in this tenant")
    return application_service.create(tenant_id, payload.name, payload.environment)


@app.get("/api/v1/applications", response_model=list[ApplicationOut])
def list_applications(
    tenant_id: str = Depends(get_tenant_id), application_service: ApplicationService = Depends(get_application_service)
):
    return list(application_service.list(tenant_id))


@app.get("/api/v1/applications/{application_id}", response_model=ApplicationOut)
def get_application(
    application_id: str,
    tenant_id: str = Depends(get_tenant_id),
    application_service: ApplicationService = Depends(get_application_service),
):
    row = application_service.get(tenant_id, application_id)
    if not row:
        raise HTTPException(404, "Application not found")
    return row


@app.post("/api/v1/incidents")
def create_incident(payload: IncidentCreate, tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)):
    app_row = db.scalar(
        select(Application).where(Application.id == payload.application_id, Application.tenant_id == tenant_id)
    )
    if not app_row:
        raise HTTPException(404, "Application not found")
    row = Incident(
        tenant_id=tenant_id, application_id=payload.application_id, title=payload.title, severity=payload.severity
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "title": row.title, "status": row.status, "severity": row.severity}


@app.get("/api/v1/incidents")
def list_incidents(tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)):
    rows = db.scalars(select(Incident).where(Incident.tenant_id == tenant_id).order_by(Incident.created_at.desc()))
    return [
        {"id": r.id, "application_id": r.application_id, "title": r.title, "severity": r.severity, "status": r.status}
        for r in rows
    ]


@app.get("/api/v1/incidents/{incident_id}")
def get_incident(incident_id: str, tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)):
    row = db.scalar(select(Incident).where(Incident.id == incident_id, Incident.tenant_id == tenant_id))
    if not row:
        raise HTTPException(404, "Incident not found")
    return {
        "id": row.id,
        "application_id": row.application_id,
        "title": row.title,
        "severity": row.severity,
        "status": row.status,
    }


@app.post("/api/v1/incidents/{incident_id}/evidence")
def add_evidence(
    incident_id: str, payload: EvidenceCreate, tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)
):
    incident = db.scalar(select(Incident).where(Incident.id == incident_id, Incident.tenant_id == tenant_id))
    if not incident:
        raise HTTPException(404, "Incident not found")
    row = Evidence(
        tenant_id=tenant_id,
        incident_id=incident_id,
        evidence_type=payload.evidence_type,
        summary=payload.summary,
        source_ref=payload.source_ref,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "incident_id": row.incident_id}


@app.post("/api/v1/remediations/{action_id}/approve")
def approve_action(
    action_id: str, payload: ApprovalDecision, tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)
):
    action = db.scalar(
        select(RemediationAction).where(RemediationAction.id == action_id, RemediationAction.tenant_id == tenant_id)
    )
    if not action:
        raise HTTPException(404, "Remediation action not found")
    if action.status != "pending_approval":
        raise HTTPException(409, "Action is not awaiting approval")
    action.status = "approved"
    action.approved_by = "development-user"  # Replace with authenticated subject claim.
    action.decided_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": action.id, "status": action.status, "note": "Approval recorded; no remediation was executed."}


@app.post("/api/v1/remediations/{action_id}/reject")
def reject_action(
    action_id: str, payload: ApprovalDecision, tenant_id: str = Depends(get_tenant_id), db: Session = Depends(get_db)
):
    action = db.scalar(
        select(RemediationAction).where(RemediationAction.id == action_id, RemediationAction.tenant_id == tenant_id)
    )
    if not action:
        raise HTTPException(404, "Remediation action not found")
    if action.status != "pending_approval":
        raise HTTPException(409, "Action is not awaiting approval")
    action.status = "rejected"
    action.approved_by = "development-user"
    action.decided_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": action.id, "status": action.status}
