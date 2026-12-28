from sqlalchemy import select

from ..database.models import Membership, Organization, Role
from .base import BaseService
from .errors import NotFoundError


class OrganizationService(BaseService):
    def create(self, user_id: str, name: str) -> tuple[Organization, Membership]:
        """Create an organization with the calling user as its owner, in one transaction."""
        org = Organization(name=name)
        self.db.add(org)
        self.db.flush()  # assign org.id
        membership = Membership(organization_id=org.id, user_id=user_id, role=Role.OWNER)
        self.db.add(membership)
        self.db.commit()
        return org, membership

    def get_membership(self, user_id: str, organization_id: str) -> Membership:
        """The caller's membership in an organization. Non-members get the same NotFoundError
        as a missing organization, so organization ids can't be probed."""
        membership = self.db.scalar(
            select(Membership).where(Membership.user_id == user_id, Membership.organization_id == organization_id)
        )
        if not membership:
            raise NotFoundError("Organization not found")
        return membership

    def list_for_user(self, user_id: str, limit: int, offset: int) -> tuple[list[tuple[Organization, Role]], int]:
        stmt = (
            select(Organization, Membership.role)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(Membership.user_id == user_id)
            .order_by(Organization.created_at.desc(), Organization.id.desc())
        )
        return self._paginate_rows(stmt, limit, offset)
