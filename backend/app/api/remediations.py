from fastapi import APIRouter

from ..schemas import ApprovalDecision
from .deps import RemediationServiceDep

router = APIRouter(prefix="/remediations", tags=["remediations"])


@router.post("/{action_id}/approve")
def approve_action(action_id: str, payload: ApprovalDecision, service: RemediationServiceDep):
    action = service.approve(action_id)
    return {"id": action.id, "status": action.status, "note": "Approval recorded; no remediation was executed."}


@router.post("/{action_id}/reject")
def reject_action(action_id: str, payload: ApprovalDecision, service: RemediationServiceDep):
    action = service.reject(action_id)
    return {"id": action.id, "status": action.status}
