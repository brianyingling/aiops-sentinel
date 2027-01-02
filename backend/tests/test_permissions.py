import re
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database.models import RemediationAction, Role
from app.database.session import SessionLocal
from app.main import app
from app.tenants.permissions import ROLE_PERMISSIONS, SYSTEM_PERMISSIONS, Permission
from tests.conftest import as_tenant, create_app, project_id

DOC = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "permissions.md"


def _table_after(header_prefix: str) -> list[str]:
    """The lines of the Markdown table whose header starts with `header_prefix`."""
    lines = DOC.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(header_prefix))
    table = []
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        table.append(line)
    return table


def _documented_table() -> dict[Role, set[Permission]]:
    """Parse the role permission table in docs/architecture/permissions.md."""
    lines = _table_after("| Permission | What it allows |")
    roles = [Role(c.strip()) for c in lines[0].strip("|").split("|")[2:]]
    table: dict[Role, set[Permission]] = {r: set() for r in roles}
    for line in lines:
        m = re.match(r"^\| `(\w+)` \|", line)
        if not m:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")][2:]
        for role, cell in zip(roles, cells, strict=True):
            if cell == "✓":
                table[role].add(Permission(m.group(1)))
    return table


DOCUMENTED = _documented_table()


def test_code_matches_documented_permission_table():
    assert set(DOCUMENTED) == set(Role), "every role needs a column in the doc"
    documented_permissions = set().union(*DOCUMENTED.values())
    assert documented_permissions == set(Permission) - SYSTEM_PERMISSIONS, "every permission needs a row in the doc"
    assert {r: set(p) for r, p in ROLE_PERMISSIONS.items()} == DOCUMENTED


def test_system_permissions_are_documented_and_held_by_no_role():
    rows = _table_after("| System permission |")
    documented = {Permission(m.group(1)) for line in rows if (m := re.match(r"^\| `(\w+)` \|", line))}
    assert documented == SYSTEM_PERMISSIONS
    for role, permissions in ROLE_PERMISSIONS.items():
        assert not permissions & SYSTEM_PERMISSIONS, f"{role} holds a system-only permission"


# --- every role x every action, through the API ------------------------------------


@pytest.fixture(scope="module")
def org():
    """An organization with one member per role, added through the members API by its owner."""
    client = TestClient(app)
    owner = as_tenant(f"perm-{uuid.uuid4()}")
    org_id = owner["X-Organization-ID"]
    headers = {Role.OWNER: owner}
    for role in Role:
        if role == Role.OWNER:
            continue
        user = f"{role.value}-{uuid.uuid4()}"
        r = client.post("/api/v1/members", json={"user": user, "role": role.value}, headers=owner)
        assert r.status_code == 200, r.text
        headers[role] = {"X-User-ID": user, "X-Organization-ID": org_id}
    app_id = create_app(client, owner, f"perm-app-{uuid.uuid4()}").json()["id"]
    incident_id = client.post("/api/v1/incidents", json={"application_id": app_id, "title": "t"}, headers=owner).json()[
        "id"
    ]
    service_id = client.post(f"/api/v1/applications/{app_id}/services", json={"name": "svc"}, headers=owner).json()[
        "id"
    ]
    return {
        "client": client,
        "headers": headers,
        "org_id": org_id,
        "app_id": app_id,
        "service_id": service_id,
        "incident_id": incident_id,
    }


def _pending_action(org) -> str:
    with SessionLocal() as db:
        action = RemediationAction(
            tenant_id=org["org_id"], incident_id=org["incident_id"], action_type="scale_service", rationale="r"
        )
        db.add(action)
        db.commit()
        return action.id


def _uniq() -> str:
    return uuid.uuid4().hex[:12]


DECISION = {"reason": "r", "approval_version": "1"}

# action name -> (permission it needs, function(org, headers) -> response)
ACTIONS = {
    "list projects": (Permission.READ, lambda o, h: o["client"].get("/api/v1/projects", headers=h)),
    "list applications": (Permission.READ, lambda o, h: o["client"].get("/api/v1/applications", headers=h)),
    "get application": (
        Permission.READ,
        lambda o, h: o["client"].get(f"/api/v1/applications/{o['app_id']}", headers=h),
    ),
    "list services": (
        Permission.READ,
        lambda o, h: o["client"].get(f"/api/v1/applications/{o['app_id']}/services", headers=h),
    ),
    "list incidents": (Permission.READ, lambda o, h: o["client"].get("/api/v1/incidents", headers=h)),
    "list members": (Permission.READ, lambda o, h: o["client"].get("/api/v1/members", headers=h)),
    "list alerts": (Permission.READ, lambda o, h: o["client"].get("/api/v1/alerts", headers=h)),
    "view detection settings": (
        Permission.READ,
        lambda o, h: o["client"].get(
            f"/api/v1/applications/{o['app_id']}/services/{o['service_id']}/detection", headers=h
        ),
    ),
    "change detection settings": (
        Permission.MANAGE_RESOURCES,
        lambda o, h: o["client"].put(
            f"/api/v1/applications/{o['app_id']}/services/{o['service_id']}/detection", json={}, headers=h
        ),
    ),
    "create project": (
        Permission.MANAGE_RESOURCES,
        lambda o, h: o["client"].post("/api/v1/projects", json={"name": _uniq()}, headers=h),
    ),
    "create application": (
        Permission.MANAGE_RESOURCES,
        lambda o, h: o["client"].post(
            "/api/v1/applications",
            json={"name": _uniq(), "project_id": project_id(o["headers"][Role.OWNER])},
            headers=h,
        ),
    ),
    "create service": (
        Permission.MANAGE_RESOURCES,
        lambda o, h: o["client"].post(
            f"/api/v1/applications/{o['app_id']}/services", json={"name": _uniq()}, headers=h
        ),
    ),
    "create incident": (
        Permission.MANAGE_INCIDENTS,
        lambda o, h: o["client"].post(
            "/api/v1/incidents", json={"application_id": o["app_id"], "title": "t"}, headers=h
        ),
    ),
    "add evidence": (
        Permission.MANAGE_INCIDENTS,
        lambda o, h: o["client"].post(
            f"/api/v1/incidents/{o['incident_id']}/evidence", json={"evidence_type": "log", "summary": "s"}, headers=h
        ),
    ),
    "approve remediation": (
        Permission.DECIDE_REMEDIATIONS,
        lambda o, h: o["client"].post(f"/api/v1/remediations/{_pending_action(o)}/approve", json=DECISION, headers=h),
    ),
    "reject remediation": (
        Permission.DECIDE_REMEDIATIONS,
        lambda o, h: o["client"].post(f"/api/v1/remediations/{_pending_action(o)}/reject", json=DECISION, headers=h),
    ),
    "add member": (
        Permission.MANAGE_MEMBERS,
        lambda o, h: o["client"].post("/api/v1/members", json={"user": _uniq(), "role": "viewer"}, headers=h),
    ),
}


@pytest.mark.parametrize("role", list(Role), ids=lambda r: r.value)
@pytest.mark.parametrize("action", list(ACTIONS))
def test_role_can_perform_action_iff_documented(org, role, action):
    permission, call = ACTIONS[action]
    r = call(org, org["headers"][role])
    if permission in DOCUMENTED[role]:
        assert r.status_code == 200, f"{role.value} should be allowed to {action}: {r.status_code} {r.text}"
    else:
        assert r.status_code == 403, f"{role.value} should be forbidden to {action}: {r.status_code} {r.text}"
        assert r.json()["error"] == {
            "code": "forbidden",
            "message": f"Your role ({role.value}) does not allow this action",
        }


def test_every_permission_is_exercised():
    # System permissions have no API action by design; test_detection_worker.py covers them.
    assert {p for p, _ in ACTIONS.values()} == set(Permission) - SYSTEM_PERMISSIONS


# --- member management rules ---------------------------------------------------------


@pytest.fixture()
def team(client):
    """A fresh organization: owner plus an admin and an engineer."""
    owner = as_tenant(f"team-{uuid.uuid4()}")
    org_id = owner["X-Organization-ID"]
    members = {}
    for role in ("admin", "engineer"):
        user = f"{role}-{uuid.uuid4()}"
        r = client.post("/api/v1/members", json={"user": user, "role": role}, headers=owner)
        members[role] = {"headers": {"X-User-ID": user, "X-Organization-ID": org_id}, "user_id": r.json()["user_id"]}
    owner_id = next(
        m["user_id"] for m in client.get("/api/v1/members", headers=owner).json()["items"] if m["role"] == "owner"
    )
    return {"owner": owner, "owner_id": owner_id, **members}


def test_members_list_shows_everyone(client, team):
    items = client.get("/api/v1/members", headers=team["engineer"]["headers"]).json()["items"]
    assert sorted(m["role"] for m in items) == ["admin", "engineer", "owner"]
    assert all(set(m) == {"user_id", "user", "role"} for m in items)


def test_admin_cannot_touch_the_owner_role(client, team):
    admin = team["admin"]["headers"]
    assert client.post("/api/v1/members", json={"user": _uniq(), "role": "owner"}, headers=admin).status_code == 403
    assert (
        client.patch(f"/api/v1/members/{team['owner_id']}", json={"role": "viewer"}, headers=admin).status_code == 403
    )
    assert client.delete(f"/api/v1/members/{team['owner_id']}", headers=admin).status_code == 403
    eng = team["engineer"]["user_id"]
    assert client.patch(f"/api/v1/members/{eng}", json={"role": "owner"}, headers=admin).status_code == 403


def test_admin_manages_non_owners(client, team):
    admin, eng = team["admin"]["headers"], team["engineer"]["user_id"]
    r = client.patch(f"/api/v1/members/{eng}", json={"role": "viewer"}, headers=admin)
    assert r.status_code == 200 and r.json()["role"] == "viewer"
    # The change takes effect on the member's next request.
    r = client.post("/api/v1/projects", json={"name": _uniq()}, headers=team["engineer"]["headers"])
    assert r.status_code == 403


def test_removed_member_loses_access(client, team):
    eng = team["engineer"]
    assert client.delete(f"/api/v1/members/{eng['user_id']}", headers=team["owner"]).status_code == 204
    assert client.get("/api/v1/applications", headers=eng["headers"]).status_code == 404


def test_last_owner_cannot_leave_or_be_demoted(client, team):
    owner, owner_id = team["owner"], team["owner_id"]
    r = client.patch(f"/api/v1/members/{owner_id}", json={"role": "admin"}, headers=owner)
    assert r.status_code == 409 and "at least one owner" in r.json()["error"]["message"]
    assert client.delete(f"/api/v1/members/{owner_id}", headers=owner).status_code == 409
    # With a second owner, the first can step down.
    second = client.post("/api/v1/members", json={"user": _uniq(), "role": "owner"}, headers=owner)
    assert second.status_code == 200
    assert client.patch(f"/api/v1/members/{owner_id}", json={"role": "admin"}, headers=owner).status_code == 200


def test_duplicate_member_conflicts(client, team):
    user = team["engineer"]["headers"]["X-User-ID"]
    r = client.post("/api/v1/members", json={"user": user, "role": "viewer"}, headers=team["owner"])
    assert r.status_code == 409


def test_unknown_member_is_404(client, team):
    r = client.patch(f"/api/v1/members/{uuid.uuid4()}", json={"role": "viewer"}, headers=team["owner"])
    assert r.status_code == 404


def test_invalid_role_is_422(client, team):
    r = client.post("/api/v1/members", json={"user": _uniq(), "role": "superuser"}, headers=team["owner"])
    assert r.status_code == 422


def test_non_members_cannot_see_members(client, team):
    outsider = {"X-User-ID": _uniq(), "X-Organization-ID": team["owner"]["X-Organization-ID"]}
    assert client.get("/api/v1/members", headers=outsider).status_code == 404


def test_members_of_other_orgs_are_not_reachable(client, team):
    other_owner = as_tenant(f"other-{uuid.uuid4()}")
    eng = team["engineer"]["user_id"]
    assert client.delete(f"/api/v1/members/{eng}", headers=other_owner).status_code == 404
