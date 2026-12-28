from fastapi import APIRouter

from ..schemas import ApprovalDecision
from ..tenants.context import Context
from .deps import RemediationServiceDep

router = APIRouter(prefix="/remediations", tags=["remediations"])


@router.post("/{action_id}/approve")
def approve_action(action_id: str, payload: ApprovalDecision, ctx: Context, service: RemediationServiceDep):
    action = service.approve(ctx.tenant_id, action_id, ctx.actor)
    return {"id": action.id, "status": action.status, "note": "Approval recorded; no remediation was executed."}


@router.post("/{action_id}/reject")
def reject_action(action_id: str, payload: ApprovalDecision, ctx: Context, service: RemediationServiceDep):
    action = service.reject(ctx.tenant_id, action_id, ctx.actor)
    return {"id": action.id, "status": action.status}
