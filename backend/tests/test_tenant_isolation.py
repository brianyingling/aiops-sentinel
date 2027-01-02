"""Every organization-scoped endpoint, attacked from another organization.

Driven by the app's real route table: `test_every_route_has_an_isolation_case` fails when a route
is added without a case below, so new endpoints can't skip this check.

The attacker owns their own organization (every permission), so a 403 can never mask a leak.
"""

import uuid

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.database.models import RemediationAction
from app.database.session import SessionLocal
from app.main import app
from tests.conftest import as_tenant, create_app, insert_alert, project_id

# Organization-agnostic routes: they act on the caller's own memberships, covered in test_organizations.
UNSCOPED_PREFIXES = ("/api/v1/organizations",)

DECISION = {"reason": "r", "approval_version": "1"}


def _scoped_routes() -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/api/v1/")
        and not route.path.startswith(UNSCOPED_PREFIXES)
        for method in route.methods
    }


@pytest.fixture(scope="module")
def world():
    client = TestClient(app)
    victim = as_tenant(f"victim-{uuid.uuid4()}")
    attacker = as_tenant(f"attacker-{uuid.uuid4()}")
    org = victim["X-Organization-ID"]

    proj = project_id(victim)
    app_id = create_app(client, victim, f"victim-app-{uuid.uuid4()}").json()["id"]
    svc = client.post(f"/api/v1/applications/{app_id}/services", json={"name": "victim-svc"}, headers=victim)
    inc = client.post("/api/v1/incidents", json={"application_id": app_id, "title": "victim"}, headers=victim)
    client.post(
        f"/api/v1/incidents/{inc.json()['id']}/evidence", json={"evidence_type": "log", "summary": "s"}, headers=victim
    )
    member = client.post("/api/v1/members", json={"user": f"vm-{uuid.uuid4()}", "role": "engineer"}, headers=victim)
    with SessionLocal() as db:
        action = RemediationAction(
            tenant_id=org, incident_id=inc.json()["id"], action_type="scale_service", rationale="r"
        )
        db.add(action)
        db.commit()
        action_id = action.id

    alert_id = insert_alert(org, app_id, svc.json()["id"])

    ids = {
        "alert_id": alert_id,
        "project_id": proj,
        "application_id": app_id,
        "service_id": svc.json()["id"],
        "incident_id": inc.json()["id"],
        "user_id": member.json()["user_id"],
        "action_id": action_id,
    }
    return {"client": client, "victim": victim, "attacker": attacker, "ids": ids}


def _snapshot(world) -> dict:
    """Everything the victim can see, to prove nothing changed."""
    c, h, ids = world["client"], world["victim"], world["ids"]
    get = lambda path: c.get(path, headers=h).json()  # noqa: E731
    return {
        "projects": get("/api/v1/projects"),
        "applications": get("/api/v1/applications"),
        "services": get(f"/api/v1/applications/{ids['application_id']}/services"),
        "incidents": get("/api/v1/incidents"),
        "members": get("/api/v1/members"),
        # Without links: a firing alert's links end at "now", so they change between calls.
        "detection": get(f"/api/v1/applications/{ids['application_id']}/services/{ids['service_id']}/detection"),
        "alerts": [{k: v for k, v in a.items() if k != "links"} for a in get("/api/v1/alerts")["items"]],
        "action_status": _action_status(ids["action_id"]),
    }


def _action_status(action_id: str) -> tuple:
    with SessionLocal() as db:
        a = db.get(RemediationAction, action_id)
        return a.status, a.approved_by


# (method, path) -> how the attacker tries to reach victim data from their own organization:
#   ("path", body)       call the path with victim ids filled in; expect 404
#   ("body", body_fn)    victim ids go in the request body; expect 404
#   ("list", key)        list in own org; victim ids must not appear (key = which id to look for)
#   ("create", body_fn)  creates in the attacker's own org; there's no foreign id to reference
#                        (covered by the wrong-organization attack and the victim snapshot)
CASES = {
    ("GET", "/api/v1/projects"): ("list", "project_id"),
    ("POST", "/api/v1/projects"): ("create", lambda ids: {"name": f"p-{uuid.uuid4()}"}),
    ("GET", "/api/v1/projects/{project_id}"): ("path", None),
    ("GET", "/api/v1/applications"): ("list", "application_id"),
    ("POST", "/api/v1/applications"): (
        "body",
        lambda ids: {"name": f"a-{uuid.uuid4()}", "project_id": ids["project_id"]},
    ),
    ("GET", "/api/v1/applications/{application_id}"): ("path", None),
    ("GET", "/api/v1/applications/{application_id}/services"): ("path", None),
    ("POST", "/api/v1/applications/{application_id}/services"): ("path", {"name": "sneaky"}),
    ("GET", "/api/v1/incidents"): ("list", "incident_id"),
    ("POST", "/api/v1/incidents"): ("body", lambda ids: {"application_id": ids["application_id"], "title": "sneaky"}),
    ("GET", "/api/v1/incidents/{incident_id}"): ("path", None),
    ("POST", "/api/v1/incidents/{incident_id}/evidence"): ("path", {"evidence_type": "log", "summary": "sneaky"}),
    ("POST", "/api/v1/remediations/{action_id}/approve"): ("path", DECISION),
    ("POST", "/api/v1/remediations/{action_id}/reject"): ("path", DECISION),
    ("GET", "/api/v1/members"): ("list", "user_id"),
    ("POST", "/api/v1/members"): ("create", lambda ids: {"user": f"m-{uuid.uuid4()}", "role": "viewer"}),
    ("PATCH", "/api/v1/members/{user_id}"): ("path", {"role": "owner"}),
    ("DELETE", "/api/v1/members/{user_id}"): ("path", None),
    ("GET", "/api/v1/applications/{application_id}/services/{service_id}/detection"): ("path", None),
    ("PUT", "/api/v1/applications/{application_id}/services/{service_id}/detection"): (
        "path",
        {"error_rate": {"enabled": False}},
    ),
    ("GET", "/api/v1/alerts"): ("list", "alert_id"),
    ("GET", "/api/v1/alerts/{alert_id}"): ("path", None),
}


def _body_for(kind, arg, ids):
    if kind in ("body", "create"):
        return arg(ids)
    if kind == "path":
        return arg
    return None


def _call(client, method, path, headers, body):
    return client.request(method, path, headers=headers, json=body)


def test_every_route_has_an_isolation_case():
    routes = _scoped_routes()
    assert routes - set(CASES) == set(), "new organization-scoped route(s) need a case in CASES"
    assert set(CASES) - routes == set(), "CASES lists route(s) that no longer exist"


@pytest.mark.parametrize("method,path", sorted(CASES), ids=lambda v: str(v))
def test_wrong_organization_header_is_404(world, method, path):
    """The attacker names the victim's organization: not a member, so 404 before anything runs."""
    kind, arg = CASES[(method, path)]
    ids = world["ids"]
    headers = {"X-User-ID": world["attacker"]["X-User-ID"], "X-Organization-ID": world["victim"]["X-Organization-ID"]}
    before = _snapshot(world)
    r = _call(world["client"], method, path.format(**ids), headers, _body_for(kind, arg, ids))
    assert r.status_code == 404, r.text
    assert r.json()["error"]["message"] == "Organization not found"
    assert _snapshot(world) == before


@pytest.mark.parametrize("method,path", sorted(CASES), ids=lambda v: str(v))
def test_victim_ids_from_own_organization_are_unreachable(world, method, path):
    """The attacker acts in their own organization but aims at the victim's resources."""
    kind, arg = CASES[(method, path)]
    ids = world["ids"]
    before = _snapshot(world)
    r = _call(world["client"], method, path.format(**ids), world["attacker"], _body_for(kind, arg, ids))
    if kind in ("path", "body"):
        assert r.status_code == 404, r.text
        assert r.json()["error"]["code"] == "not_found"
    elif kind == "list":
        assert r.status_code == 200, r.text
        listed = {item.get("id") or item.get("user_id") for item in r.json()["items"]}
        assert ids[arg] not in listed
    else:  # create: succeeds, but only inside the attacker's organization
        assert r.status_code == 200, r.text
    assert _snapshot(world) == before
