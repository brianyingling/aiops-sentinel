import pytest

from app.config import settings
from app.database.session import SessionLocal
from app.dev import seed as dev_seed
from app.dev.seed import (
    DEMO_APP_ID,
    DEMO_ORG_ID,
    DEMO_PROJECT_ID,
    DEMO_REMEDIATION_FOR_OWNER_ID,
    DEMO_REMEDIATION_ID,
    DEMO_REMEDIATION_TO_REJECT_ID,
    MEMBERS,
    OTHER_APP_ID,
    OTHER_ORG_ID,
    NotDevelopmentError,
    seed,
)


@pytest.fixture()
def seeded(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    with SessionLocal() as db:
        return seed(db)


def _as(user: str, org: str) -> dict:
    return {"X-User-ID": user, "X-Organization-ID": org}


@pytest.mark.parametrize("env", ["production", "staging", "test"])
def test_refuses_outside_development(monkeypatch, env):
    monkeypatch.setattr(settings, "app_env", env)
    with SessionLocal() as db, pytest.raises(NotDevelopmentError, match="Refusing to seed"):
        seed(db)


def test_main_exits_nonzero_outside_development(monkeypatch, capsys):
    monkeypatch.setattr(settings, "app_env", "production")
    assert dev_seed.main() == 1
    assert "Refusing to seed" in capsys.readouterr().err


def test_app_env_defaults_to_production(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("APP_ENV", raising=False)
    assert Settings(_env_file=None).app_env == "production"


def test_rerunning_is_idempotent(seeded, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    with SessionLocal() as db:
        again = seed(db)
    assert again.created == []
    assert len(again.existing) == len(seeded.created) + len(seeded.existing)


def test_every_seeded_user_has_their_role_in_demo_org(client, seeded):
    for user, org_id, role in MEMBERS:
        orgs = client.get("/api/v1/organizations", headers={"X-User-ID": user}).json()["items"]
        assert {"id": org_id, "role": role.value} in [{"id": o["id"], "role": o["role"]} for o in orgs]


def test_seeded_headers_work_and_are_isolated(client, seeded):
    demo = _as("dev-viewer", DEMO_ORG_ID)
    assert client.get(f"/api/v1/applications/{DEMO_APP_ID}", headers=demo).json()["name"] == "checkout-api"
    # The outsider can't reach Demo Org, or its application from their own org.
    assert client.get("/api/v1/applications", headers=_as("dev-outsider", DEMO_ORG_ID)).status_code == 404
    other = _as("dev-outsider", OTHER_ORG_ID)
    assert client.get(f"/api/v1/applications/{DEMO_APP_ID}", headers=other).status_code == 404
    assert client.get(f"/api/v1/applications/{OTHER_APP_ID}", headers=other).status_code == 200


def test_seeded_remediation_can_be_decided(client, seeded):
    r = client.post(
        f"/api/v1/remediations/{DEMO_REMEDIATION_ID}/approve",
        json={"reason": "seed check", "approval_version": "1"},
        headers=_as("dev-approver", DEMO_ORG_ID),
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"


def test_seeded_project_and_services(client, seeded):
    h = _as("dev-viewer", DEMO_ORG_ID)
    assert client.get(f"/api/v1/projects/{DEMO_PROJECT_ID}", headers=h).json()["name"] == "Storefront"
    assert client.get(f"/api/v1/applications/{DEMO_APP_ID}", headers=h).json()["project_id"] == DEMO_PROJECT_ID
    services = client.get(f"/api/v1/applications/{DEMO_APP_ID}/services", headers=h).json()["items"]
    assert sorted(s["name"] for s in services) == ["checkout-api", "checkout-worker", "inventory-api"]


def test_each_seeded_remediation_scenario_works(client, seeded):
    decision = {"reason": "seed scenario", "approval_version": "1"}
    url = "/api/v1/remediations/{}/{}"
    # Permission is checked first, so roles without it get 403 even on pending actions.
    r = client.post(
        url.format(DEMO_REMEDIATION_FOR_OWNER_ID, "approve"), json=decision, headers=_as("dev-engineer", DEMO_ORG_ID)
    )
    assert r.status_code == 403
    r = client.post(
        url.format(DEMO_REMEDIATION_FOR_OWNER_ID, "approve"), json=decision, headers=_as("dev-owner", DEMO_ORG_ID)
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"
    r = client.post(
        url.format(DEMO_REMEDIATION_TO_REJECT_ID, "reject"), json=decision, headers=_as("dev-approver", DEMO_ORG_ID)
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    # Once decided, a second decision conflicts.
    r = client.post(
        url.format(DEMO_REMEDIATION_TO_REJECT_ID, "approve"), json=decision, headers=_as("dev-owner", DEMO_ORG_ID)
    )
    assert r.status_code == 409
