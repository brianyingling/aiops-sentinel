from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from ..database.session import get_db
from ..services import (
    AlertService,
    ApplicationService,
    DetectionSettingsService,
    IncidentService,
    MemberService,
    OrganizationService,
    ProjectService,
    RemediationService,
)
from ..tenants.context import Context

# Organization-scoped services get the caller's context (tenant + role) and enforce permissions
# themselves. FastAPI resolves Context once per request, so routes and services share it.


def get_alert_service(ctx: Context, db: Session = Depends(get_db)) -> AlertService:
    return AlertService(db, ctx)


def get_application_service(ctx: Context, db: Session = Depends(get_db)) -> ApplicationService:
    return ApplicationService(db, ctx)


def get_detection_settings_service(ctx: Context, db: Session = Depends(get_db)) -> DetectionSettingsService:
    return DetectionSettingsService(db, ctx)


def get_incident_service(ctx: Context, db: Session = Depends(get_db)) -> IncidentService:
    return IncidentService(db, ctx)


def get_member_service(ctx: Context, db: Session = Depends(get_db)) -> MemberService:
    return MemberService(db, ctx)


def get_project_service(ctx: Context, db: Session = Depends(get_db)) -> ProjectService:
    return ProjectService(db, ctx)


def get_remediation_service(ctx: Context, db: Session = Depends(get_db)) -> RemediationService:
    return RemediationService(db, ctx)


# Runs before an organization is chosen, so it has no tenant context.
def get_organization_service(db: Session = Depends(get_db)) -> OrganizationService:
    return OrganizationService(db)


AlertServiceDep = Annotated[AlertService, Depends(get_alert_service)]
ApplicationServiceDep = Annotated[ApplicationService, Depends(get_application_service)]
DetectionSettingsServiceDep = Annotated[DetectionSettingsService, Depends(get_detection_settings_service)]
IncidentServiceDep = Annotated[IncidentService, Depends(get_incident_service)]
MemberServiceDep = Annotated[MemberService, Depends(get_member_service)]
OrganizationServiceDep = Annotated[OrganizationService, Depends(get_organization_service)]
ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]
RemediationServiceDep = Annotated[RemediationService, Depends(get_remediation_service)]
