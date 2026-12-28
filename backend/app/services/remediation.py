from datetime import datetime, timezone

from sqlalchemy import select

from ..database.models import RemediationAction
from .base import BaseService
from .errors import ConflictError, NotFoundError


class RemediationService(BaseService):
    def get(self, tenant_id: str, action_id: str) -> RemediationAction:
        action = self.db.scalar(
            select(RemediationAction).where(RemediationAction.id == action_id, RemediationAction.tenant_id == tenant_id)
        )
        if not action:
            raise NotFoundError("Remediation action not found")
        return action

    def approve(self, tenant_id: str, action_id: str, actor: str) -> RemediationAction:
        # Records the decision only; no remediation is executed.
        return self._decide(tenant_id, action_id, actor, "approved")

    def reject(self, tenant_id: str, action_id: str, actor: str) -> RemediationAction:
        return self._decide(tenant_id, action_id, actor, "rejected")

    def _decide(self, tenant_id: str, action_id: str, actor: str, status: str) -> RemediationAction:
        action = self.get(tenant_id, action_id)
        if action.status != "pending_approval":
            raise ConflictError("Action is not awaiting approval")
        action.status = status
        action.approved_by = actor
        action.decided_at = datetime.now(timezone.utc)
        self.db.commit()
        return action
