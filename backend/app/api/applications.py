from fastapi import APIRouter

from ..schemas import ApplicationCreate, ApplicationOut, Page
from ..tenants.context import Context
from .deps import ApplicationServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/applications", tags=["applications"])


@router.post("", response_model=ApplicationOut)
def create_application(payload: ApplicationCreate, ctx: Context, service: ApplicationServiceDep):
    return service.create(ctx.tenant_id, payload.name, payload.environment)


@router.get("", response_model=Page[ApplicationOut])
def list_applications(ctx: Context, page: Pagination, service: ApplicationServiceDep):
    items, total = service.list(ctx.tenant_id, page.limit, page.offset)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(application_id: str, ctx: Context, service: ApplicationServiceDep):
    return service.get(ctx.tenant_id, application_id)
