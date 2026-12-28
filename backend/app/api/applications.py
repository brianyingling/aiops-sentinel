from typing import Annotated

from fastapi import APIRouter, Query

from ..schemas import ApplicationCreate, ApplicationOut, Page, ServiceCreate, ServiceOut
from .deps import ApplicationServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/applications", tags=["applications"])


@router.post("", response_model=ApplicationOut)
def create_application(payload: ApplicationCreate, service: ApplicationServiceDep):
    return service.create(payload.project_id, payload.name, payload.environment)


@router.get("", response_model=Page[ApplicationOut])
def list_applications(
    page: Pagination,
    service: ApplicationServiceDep,
    project_id: Annotated[str | None, Query(max_length=36)] = None,
):
    items, total = service.list(page.limit, page.offset, project_id=project_id)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(application_id: str, service: ApplicationServiceDep):
    return service.get(application_id)


@router.post("/{application_id}/services", response_model=ServiceOut)
def create_service(application_id: str, payload: ServiceCreate, service: ApplicationServiceDep):
    return service.create_service(application_id, payload.name)


@router.get("/{application_id}/services", response_model=Page[ServiceOut])
def list_services(application_id: str, page: Pagination, service: ApplicationServiceDep):
    items, total = service.list_services(application_id, page.limit, page.offset)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)
