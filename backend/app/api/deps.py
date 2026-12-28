from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from ..database.session import get_db
from ..services import ApplicationService, IncidentService, RemediationService


def get_application_service(db: Session = Depends(get_db)) -> ApplicationService:
    return ApplicationService(db)


def get_incident_service(db: Session = Depends(get_db)) -> IncidentService:
    return IncidentService(db)


def get_remediation_service(db: Session = Depends(get_db)) -> RemediationService:
    return RemediationService(db)


ApplicationServiceDep = Annotated[ApplicationService, Depends(get_application_service)]
IncidentServiceDep = Annotated[IncidentService, Depends(get_incident_service)]
RemediationServiceDep = Annotated[RemediationService, Depends(get_remediation_service)]
