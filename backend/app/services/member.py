from sqlalchemy import func, select

from ..database.models import Membership, Role, User
from ..tenants.permissions import Permission
from .base import TenantService
from .errors import ConflictError, ForbiddenError, NotFoundError
from .user import UserService


class MemberService(TenantService):
    """Membership management for the caller's organization.

    Rules on top of the permission table:
    - Only owners can grant the owner role, or change or remove an existing owner.
    - An organization always keeps at least one owner.
    """

    def list(self, limit: int, offset: int) -> tuple[list[tuple[Membership, str]], int]:
        self._require(Permission.READ)
        stmt = (
            select(Membership, User.external_id)
            .join(User, User.id == Membership.user_id)
            .where(Membership.organization_id == self.tenant_id)
            .order_by(Membership.created_at.desc(), Membership.id.desc())
        )
        return self._paginate_rows(stmt, limit, offset)

    def add(self, external_id: str, role: Role) -> tuple[Membership, str]:
        self._require(Permission.MANAGE_MEMBERS)
        self._require_owner_for(role)
        # The user record is created now if this identity hasn't signed in yet.
        user = UserService(self.db).get_or_create(external_id)
        if self._find(user.id):
            raise ConflictError("User is already a member of this organization")
        membership = Membership(organization_id=self.tenant_id, user_id=user.id, role=role)
        self.db.add(membership)
        self.db.commit()
        self.db.refresh(membership)
        return membership, user.external_id

    def change_role(self, user_id: str, role: Role) -> tuple[Membership, str]:
        self._require(Permission.MANAGE_MEMBERS)
        membership = self._get(user_id)
        self._require_owner_for(membership.role)
        self._require_owner_for(role)
        if membership.role == Role.OWNER and role != Role.OWNER:
            self._keep_an_owner()
        membership.role = role
        self.db.commit()
        return membership, self._external_id(user_id)

    def remove(self, user_id: str) -> None:
        self._require(Permission.MANAGE_MEMBERS)
        membership = self._get(user_id)
        self._require_owner_for(membership.role)
        if membership.role == Role.OWNER:
            self._keep_an_owner()
        self.db.delete(membership)
        self.db.commit()

    def _find(self, user_id: str) -> Membership | None:
        return self.db.scalar(
            select(Membership).where(Membership.organization_id == self.tenant_id, Membership.user_id == user_id)
        )

    def _get(self, user_id: str) -> Membership:
        membership = self._find(user_id)
        if not membership:
            raise NotFoundError("Member not found")
        return membership

    def _external_id(self, user_id: str) -> str:
        return self.db.scalar(select(User.external_id).where(User.id == user_id))

    def _require_owner_for(self, role: Role) -> None:
        if role == Role.OWNER and self.ctx.role != Role.OWNER:
            raise ForbiddenError("Only owners can grant, change or remove the owner role")

    def _keep_an_owner(self) -> None:
        # Not race-proof under concurrent demotions; acceptable until member changes are audited/locked.
        owners = self.db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.organization_id == self.tenant_id, Membership.role == Role.OWNER)
        )
        if owners <= 1:
            raise ConflictError("An organization must keep at least one owner")
