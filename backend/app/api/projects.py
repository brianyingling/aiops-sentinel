from fastapi import APIRouter

from ..schemas import Page, ProjectCreate, ProjectOut
from .deps import ProjectServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut)
def create_project(payload: ProjectCreate, service: ProjectServiceDep):
    return service.create(payload.name)


@router.get("", response_model=Page[ProjectOut])
def list_projects(page: Pagination, service: ProjectServiceDep):
    items, total = service.list(page.limit, page.offset)
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, service: ProjectServiceDep):
    return service.get(project_id)
