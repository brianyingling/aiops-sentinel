from fastapi import APIRouter

from ..schemas import Page, ProjectCreate, ProjectOut
from ..tenants.context import Context
from .deps import ProjectServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut)
def create_project(payload: ProjectCreate, ctx: Context, service: ProjectServiceDep):
    return service.create(ctx.tenant_id, payload.name)


@router.get("", response_model=Page[ProjectOut])
def list_projects(ctx: Context, page: Pagination, service: ProjectServiceDep):
    items, total = service.list(ctx.tenant_id, page.limit, page.offset)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, ctx: Context, service: ProjectServiceDep):
    return service.get(ctx.tenant_id, project_id)
