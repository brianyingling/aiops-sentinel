from fastapi import APIRouter, Response

from ..schemas import MemberCreate, MemberOut, MemberUpdate, Page
from .deps import MemberServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/members", tags=["members"])


def _out(membership, external_id: str) -> MemberOut:
    return MemberOut(user_id=membership.user_id, user=external_id, role=membership.role)


@router.get("", response_model=Page[MemberOut])
def list_members(page: Pagination, service: MemberServiceDep):
    rows, total = service.list(page.limit, page.offset)
    return Page(items=[_out(m, ext) for m, ext in rows], total=total, limit=page.limit, offset=page.offset)


@router.post("", response_model=MemberOut)
def add_member(payload: MemberCreate, service: MemberServiceDep):
    return _out(*service.add(payload.user, payload.role))


@router.patch("/{user_id}", response_model=MemberOut)
def change_member_role(user_id: str, payload: MemberUpdate, service: MemberServiceDep):
    return _out(*service.change_role(user_id, payload.role))


@router.delete("/{user_id}", status_code=204, response_class=Response)
def remove_member(user_id: str, service: MemberServiceDep):
    service.remove(user_id)
