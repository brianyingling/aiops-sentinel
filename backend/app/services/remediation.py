from datetime import datetime, timezone

from sqlalchemy import select

from ..database.models import RemediationAction
from ..tenants.permissions import Permission
from .base import TenantService
from .errors import ConflictError, NotFoundError


class RemediationService(TenantService):
    def get(self, action_id: str) -> RemediationAction:
        self._require(Permission.READ)
        action = self.db.scalar(
            select(RemediationAction).where(
                RemediationAction.id == action_id, RemediationAction.tenant_id == self.tenant_id
            )
        )
        if not action:
            raise NotFoundError("Remediation action not found")
        return action

    def approve(self, action_id: str) -> RemediationAction:
        # Records the decision only; no remediation is executed.
        return self._decide(action_id, "approved")

    def reject(self, action_id: str) -> RemediationAction:
        return self._decide(action_id, "rejected")

    def _decide(self, action_id: str, status: str) -> RemediationAction:
        self._require(Permission.DECIDE_REMEDIATIONS)
        action = self.get(action_id)
        if action.status != "pending_approval":
            raise ConflictError("Action is not awaiting approval")
        action.status = status
        action.approved_by = self.ctx.actor
        action.decided_at = datetime.now(timezone.utc)
        self.db.commit()
        return action
