import uuid

import pytest

from app.database.models import RemediationAction
from app.database.session import SessionLocal
from tests.conftest import as_tenant

DECISION = {"reason": "looks safe", "approval_version": "1"}


@pytest.fixture()
def pending_action(client):
    h = as_tenant("t-rem")
    app_id = client.post("/api/v1/applications", json={"name": f"svc-{uuid.uuid4()}"}, headers=h).json()["id"]
    inc_id = client.post("/api/v1/incidents", json={"application_id": app_id, "title": "x"}, headers=h).json()["id"]
    with SessionLocal() as db:
        action = RemediationAction(
            tenant_id=h["X-Organization-ID"], incident_id=inc_id, action_type="scale_service", rationale="r"
        )
        db.add(action)
        db.commit()
        return action.id


def test_approve_then_second_decision_conflicts(client, pending_action):
    h = as_tenant("t-rem")
    r = client.post(f"/api/v1/remediations/{pending_action}/approve", json=DECISION, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    r = client.post(f"/api/v1/remediations/{pending_action}/reject", json=DECISION, headers=h)
    assert r.status_code == 409


def test_reject(client, pending_action):
    r = client.post(f"/api/v1/remediations/{pending_action}/reject", json=DECISION, headers=as_tenant("t-rem"))
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_cross_tenant_decision_is_denied(client, pending_action):
    r = client.post(f"/api/v1/remediations/{pending_action}/approve", json=DECISION, headers=as_tenant("t-other"))
    assert r.status_code == 404
