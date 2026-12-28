from fastapi import APIRouter

from ..schemas import ApplicationCreate, ApplicationOut
from ..tenants.context import Context
from .deps import ApplicationServiceDep

router = APIRouter(prefix="/applications", tags=["applications"])


@router.post("", response_model=ApplicationOut)
def create_application(payload: ApplicationCreate, ctx: Context, service: ApplicationServiceDep):
    return service.create(ctx.tenant_id, payload.name, payload.environment)


@router.get("", response_model=list[ApplicationOut])
def list_applications(ctx: Context, service: ApplicationServiceDep):
    return service.list(ctx.tenant_id)


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(application_id: str, ctx: Context, service: ApplicationServiceDep):
    return service.get(ctx.tenant_id, application_id)
