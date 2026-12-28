from fastapi import APIRouter

from ..schemas import OrganizationCreate, OrganizationOut, Page
from ..tenants.context import UserCtx
from .deps import OrganizationServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.post("", response_model=OrganizationOut)
def create_organization(payload: OrganizationCreate, user: UserCtx, service: OrganizationServiceDep):
    org, membership = service.create(user.user_id, payload.name)
    return OrganizationOut(id=org.id, name=org.name, role=membership.role)


@router.get("", response_model=Page[OrganizationOut])
def list_organizations(user: UserCtx, page: Pagination, service: OrganizationServiceDep):
    rows, total = service.list_for_user(user.user_id, page.limit, page.offset)
    items = [OrganizationOut(id=org.id, name=org.name, role=role) for org, role in rows]
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)
