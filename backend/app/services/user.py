from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..database.models import User
from .base import BaseService


class UserService(BaseService):
    def get_or_create(self, external_id: str) -> User:
        """Just-in-time provisioning: the first request from a new identity creates its user,
        as an OIDC login would. Authentication itself happens before this is called."""
        user = self.find(external_id)
        if user:
            return user
        try:
            user = User(external_id=external_id)
            self.db.add(user)
            self.db.commit()
        except IntegrityError:
            # A concurrent first request created it; use theirs.
            self.db.rollback()
            user = self.find(external_id)
        return user

    def find(self, external_id: str) -> User | None:
        return self.db.scalar(select(User).where(User.external_id == external_id))
