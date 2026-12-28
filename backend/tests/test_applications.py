from tests.conftest import as_tenant, create_app, project_id


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_missing_tenant_is_rejected(client):
    assert client.get("/api/v1/applications").status_code == 401


def test_create_and_list_application(client):
    r = create_app(client, as_tenant("t-create"), "api", environment="staging")
    assert r.status_code == 200
    assert r.json()["project_id"] == project_id(as_tenant("t-create"))
    listed = client.get("/api/v1/applications", headers=as_tenant("t-create")).json()
    assert [a["name"] for a in listed["items"]] == ["api"]


def test_duplicate_name_in_tenant_conflicts(client):
    h = as_tenant("t-dup")
    assert create_app(client, h, "dup").status_code == 200
    assert create_app(client, h, "dup").status_code == 409


def test_cross_tenant_access_is_denied(client):
    app_id = create_app(client, as_tenant("t-a"), "private").json()["id"]
    assert client.get(f"/api/v1/applications/{app_id}", headers=as_tenant("t-b")).status_code == 404
    assert client.get("/api/v1/applications", headers=as_tenant("t-b")).json()["items"] == []
    # Tenant B cannot open an incident against tenant A's application.
    r = client.post("/api/v1/incidents", json={"application_id": app_id, "title": "x"}, headers=as_tenant("t-b"))
    assert r.status_code == 404
