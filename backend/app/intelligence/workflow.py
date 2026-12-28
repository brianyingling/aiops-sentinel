"""Minimal LangGraph skeleton. It proposes an allowlisted action; it never executes it."""

from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

ALLOWED_ACTIONS = {"scale_service", "rollback_deployment", "restart_service"}


class InvestigationState(TypedDict, total=False):
    incident_id: str
    tenant_id: str
    evidence: list[dict[str, Any]]
    findings: list[str]
    hypotheses: list[dict[str, Any]]
    remediation_proposal: dict[str, Any]
    approval_status: str
    status: str


def triage(state: InvestigationState):
    return {"status": "investigating"}


def inspect_evidence(state: InvestigationState):
    # Replace with read-only, tenant-scoped tools querying metrics/logs/traces.
    evidence = state.get("evidence", [])
    findings = [f"Observed {item.get('evidence_type', 'evidence')}: {item.get('summary', '')}" for item in evidence]
    return {"findings": findings}


def propose_action(state: InvestigationState):
    # Deterministic placeholder. In production, LLM output must validate against a strict schema.
    proposal = {
        "action_type": "scale_service",
        "parameters": {"replicas_delta": 1},
        "risk_level": "medium",
        "requires_approval": True,
        "reason": "Illustrative proposal only; replace with evidence-grounded planning.",
    }
    if proposal["action_type"] not in ALLOWED_ACTIONS:
        raise ValueError("Action is not allowlisted")
    return {"remediation_proposal": proposal, "approval_status": "required", "status": "awaiting_human_approval"}


def build_graph():
    graph = StateGraph(InvestigationState)
    graph.add_node("triage", triage)
    graph.add_node("inspect_evidence", inspect_evidence)
    graph.add_node("propose_action", propose_action)
    graph.set_entry_point("triage")
    graph.add_edge("triage", "inspect_evidence")
    graph.add_edge("inspect_evidence", "propose_action")
    graph.add_edge("propose_action", END)
    return graph.compile()


workflow = build_graph()
