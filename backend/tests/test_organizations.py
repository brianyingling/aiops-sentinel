import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.database.models import Application, Membership, Role, User
from app.database.session import SessionLocal
from tests.conftest import as_tenant, as_user


def _uid() -> str:
    return f"u-{uuid.uuid4()}"


# --- organizations API ------------------------------------------------------


def test_create_organization_makes_caller_owner(client):
    user = as_user(_uid())
    r = client.post("/api/v1/organizations", json={"name": "Acme"}, headers=user)
    assert r.status_code == 200
    org = r.json()
    assert org["name"] == "Acme" and org["role"] == "owner"

    listed = client.get("/api/v1/organizations", headers=user).json()
    assert listed["total"] == 1 and listed["items"] == [org]


def test_user_only_lists_their_own_organizations(client):
    alice, bob = as_user(_uid()), as_user(_uid())
    client.post("/api/v1/organizations", json={"name": "A1"}, headers=alice)
    client.post("/api/v1/organizations", json={"name": "A2"}, headers=alice)
    client.post("/api/v1/organizations", json={"name": "B1"}, headers=bob)
    assert sorted(o["name"] for o in client.get("/api/v1/organizations", headers=alice).json()["items"]) == ["A1", "A2"]
    assert [o["name"] for o in client.get("/api/v1/organizations", headers=bob).json()["items"]] == ["B1"]


def test_list_shows_callers_role_per_organization(client):
    owner, member = as_user(_uid()), as_user(_uid())
    org_id = client.post("/api/v1/organizations", json={"name": "Shared"}, headers=owner).json()["id"]
    client.get("/api/v1/organizations", headers=member)  # provisions the member's user
    with SessionLocal() as db:
        member_id = db.scalar(select(User.id).where(User.external_id == member["X-User-ID"]))
        db.add(Membership(organization_id=org_id, user_id=member_id, role=Role.VIEWER))
        db.commit()
    assert client.get("/api/v1/organizations", headers=member).json()["items"][0]["role"] == "viewer"


def test_organization_name_is_validated(client):
    r = client.post("/api/v1/organizations", json={"name": ""}, headers=as_user(_uid()))
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


# --- identity and organization context --------------------------------------


def test_missing_user_identity_is_401(client):
    r = client.get("/api/v1/organizations")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_missing_organization_header_is_400(client):
    r = client.get("/api/v1/applications", headers=as_user(_uid()))
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"


def test_non_member_and_unknown_organization_look_identical(client):
    victim_org = as_tenant("org-victim")["X-Organization-ID"]
    outsider = as_user(_uid())
    as_member_elsewhere = client.get("/api/v1/applications", headers={**outsider, "X-Organization-ID": victim_org})
    unknown = client.get("/api/v1/applications", headers={**outsider, "X-Organization-ID": str(uuid.uuid4())})
    assert as_member_elsewhere.status_code == unknown.status_code == 404
    assert as_member_elsewhere.json() == unknown.json()


def test_user_is_provisioned_once(client):
    user = as_user(_uid())
    for _ in range(3):
        client.get("/api/v1/organizations", headers=user)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.external_id == user["X-User-ID"])) == 1


def test_data_is_scoped_to_the_selected_organization(client):
    user = as_user(_uid())
    org_a = client.post("/api/v1/organizations", json={"name": "A"}, headers=user).json()["id"]
    org_b = client.post("/api/v1/organizations", json={"name": "B"}, headers=user).json()["id"]
    in_a, in_b = {**user, "X-Organization-ID": org_a}, {**user, "X-Organization-ID": org_b}
    client.post("/api/v1/applications", json={"name": "only-in-a"}, headers=in_a)
    assert [a["name"] for a in client.get("/api/v1/applications", headers=in_a).json()["items"]] == ["only-in-a"]
    assert client.get("/api/v1/applications", headers=in_b).json()["items"] == []


def test_remediation_decision_records_the_acting_user(client):
    from app.database.models import RemediationAction

    h = as_tenant("org-approver")
    app_id = client.post("/api/v1/applications", json={"name": "svc"}, headers=h).json()["id"]
    inc_id = client.post("/api/v1/incidents", json={"application_id": app_id, "title": "x"}, headers=h).json()["id"]
    with SessionLocal() as db:
        action = RemediationAction(
            tenant_id=h["X-Organization-ID"], incident_id=inc_id, action_type="scale_service", rationale="r"
        )
        db.add(action)
        db.commit()
        action_id = action.id
    decision = {"reason": "ok", "approval_version": "1"}
    assert client.post(f"/api/v1/remediations/{action_id}/approve", json=decision, headers=h).status_code == 200
    with SessionLocal() as db:
        approver = db.get(User, db.get(RemediationAction, action_id).approved_by)
        assert approver.external_id == h["X-User-ID"]


# --- database-level enforcement ---------------------------------------------


def test_tenant_id_must_reference_an_organization():
    with SessionLocal() as db:
        db.add(Application(tenant_id="no-such-org", name="orphan"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_membership_role_is_constrained():
    org_id = as_tenant("org-role-check")["X-Organization-ID"]
    with SessionLocal() as db:
        user_id = db.scalar(select(Membership.user_id).where(Membership.organization_id == org_id))
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO memberships (id, organization_id, user_id, role, created_at) "
                    "VALUES (:id, :org, :user, 'superuser', CURRENT_TIMESTAMP)"
                ),
                {"id": str(uuid.uuid4()), "org": org_id, "user": user_id},
            )


def test_user_has_one_membership_per_organization():
    org_id = as_tenant("org-dup-member")["X-Organization-ID"]
    with SessionLocal() as db:
        user_id = db.scalar(select(Membership.user_id).where(Membership.organization_id == org_id))
        db.add(Membership(organization_id=org_id, user_id=user_id, role=Role.ADMIN))
        with pytest.raises(IntegrityError):
            db.commit()
