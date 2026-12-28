import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.database.models import Application, Evidence, Incident, RemediationAction, Service
from app.database.session import SessionLocal
from tests.conftest import as_tenant, create_app, project_id

# --- projects -------------------------------------------------------------------


def test_create_list_get_project(client):
    h = as_tenant("p-crud")
    r = client.post("/api/v1/projects", json={"name": "Payments"}, headers=h)
    assert r.status_code == 200
    proj = r.json()
    assert proj["name"] == "Payments"
    assert proj in client.get("/api/v1/projects", headers=h).json()["items"]
    assert client.get(f"/api/v1/projects/{proj['id']}", headers=h).json() == proj


def test_project_name_unique_per_organization(client):
    a, b = as_tenant("p-dup-a"), as_tenant("p-dup-b")
    assert client.post("/api/v1/projects", json={"name": "Core"}, headers=a).status_code == 200
    assert client.post("/api/v1/projects", json={"name": "Core"}, headers=a).status_code == 409
    assert client.post("/api/v1/projects", json={"name": "Core"}, headers=b).status_code == 200


def test_project_cross_tenant_is_404(client):
    pid = project_id(as_tenant("p-own"))
    assert client.get(f"/api/v1/projects/{pid}", headers=as_tenant("p-other")).status_code == 404


# --- applications in projects -----------------------------------------------------


def test_application_requires_project(client):
    r = client.post("/api/v1/applications", json={"name": "no-project"}, headers=as_tenant("p-req"))
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["loc"] == ["body", "project_id"]


def test_application_with_unknown_or_foreign_project_is_404(client):
    mine, theirs = as_tenant("p-mine"), as_tenant("p-theirs")
    body = {"name": "x", "project_id": project_id(theirs)}
    r = client.post("/api/v1/applications", json=body, headers=mine)
    assert r.status_code == 404 and r.json()["error"]["message"] == "Project not found"
    body["project_id"] = "00000000-0000-0000-0000-000000000000"
    assert client.post("/api/v1/applications", json=body, headers=mine).status_code == 404


def test_list_applications_filtered_by_project(client):
    h = as_tenant("p-filter")
    other = client.post("/api/v1/projects", json={"name": "Other"}, headers=h).json()["id"]
    create_app(client, h, "in-test-project")
    client.post("/api/v1/applications", json={"name": "in-other", "project_id": other}, headers=h)
    names = lambda q: [a["name"] for a in client.get(f"/api/v1/applications{q}", headers=h).json()["items"]]  # noqa: E731
    assert names(f"?project_id={other}") == ["in-other"]
    assert names(f"?project_id={project_id(h)}") == ["in-test-project"]
    assert sorted(names("")) == ["in-other", "in-test-project"]


# --- services -------------------------------------------------------------------


def test_create_and_list_services(client):
    h = as_tenant("s-crud")
    app_id = create_app(client, h, "shop").json()["id"]
    for name in ("shop-api", "shop-worker"):
        r = client.post(f"/api/v1/applications/{app_id}/services", json={"name": name}, headers=h)
        assert r.status_code == 200 and r.json()["application_id"] == app_id
    listed = client.get(f"/api/v1/applications/{app_id}/services", headers=h).json()
    assert listed["total"] == 2 and sorted(s["name"] for s in listed["items"]) == ["shop-api", "shop-worker"]


def test_service_name_unique_per_application(client):
    h = as_tenant("s-dup")
    app1, app2 = create_app(client, h, "one").json()["id"], create_app(client, h, "two").json()["id"]
    assert client.post(f"/api/v1/applications/{app1}/services", json={"name": "api"}, headers=h).status_code == 200
    assert client.post(f"/api/v1/applications/{app1}/services", json={"name": "api"}, headers=h).status_code == 409
    assert client.post(f"/api/v1/applications/{app2}/services", json={"name": "api"}, headers=h).status_code == 200


def test_services_cross_tenant_is_404(client):
    owner, outsider = as_tenant("s-owner"), as_tenant("s-outsider")
    app_id = create_app(client, owner, "private").json()["id"]
    url = f"/api/v1/applications/{app_id}/services"
    assert client.post(url, json={"name": "sneaky"}, headers=outsider).status_code == 404
    assert client.get(url, headers=outsider).status_code == 404


# --- database-level tenant-aware foreign keys -------------------------------------
# These bypass the services on purpose: the database must reject cross-tenant links on its own.


@pytest.fixture()
def two_tenants(client):
    a, b = as_tenant("fk-a"), as_tenant("fk-b")
    app_a = create_app(client, a, f"app-a-{uuid.uuid4()}").json()["id"]
    inc_a = client.post("/api/v1/incidents", json={"application_id": app_a, "title": "t"}, headers=a).json()["id"]
    return {
        "org_a": a["X-Organization-ID"],
        "org_b": b["X-Organization-ID"],
        "project_a": project_id(a),
        "app_a": app_a,
        "incident_a": inc_a,
    }


def _rejects(row) -> None:
    with SessionLocal() as db:
        db.add(row)
        with pytest.raises(IntegrityError):
            db.commit()


def test_db_rejects_application_in_another_tenants_project(two_tenants):
    t = two_tenants
    _rejects(Application(tenant_id=t["org_b"], project_id=t["project_a"], name="cross"))


def test_db_rejects_service_on_another_tenants_application(two_tenants):
    t = two_tenants
    _rejects(Service(tenant_id=t["org_b"], application_id=t["app_a"], name="cross"))


def test_db_rejects_incident_on_another_tenants_application(two_tenants):
    t = two_tenants
    _rejects(Incident(tenant_id=t["org_b"], application_id=t["app_a"], title="cross"))


def test_db_rejects_evidence_on_another_tenants_incident(two_tenants):
    t = two_tenants
    _rejects(Evidence(tenant_id=t["org_b"], incident_id=t["incident_a"], evidence_type="log", summary="x"))


def test_db_rejects_remediation_on_another_tenants_incident(two_tenants):
    t = two_tenants
    _rejects(
        RemediationAction(tenant_id=t["org_b"], incident_id=t["incident_a"], action_type="scale_service", rationale="x")
    )


def test_db_accepts_same_tenant_links(two_tenants):
    t = two_tenants
    with SessionLocal() as db:
        db.add(Service(tenant_id=t["org_a"], application_id=t["app_a"], name="same-tenant"))
        db.commit()
