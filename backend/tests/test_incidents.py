from tests.conftest import as_tenant


def _app(client, tenant, name):
    return client.post("/api/v1/applications", json={"name": name}, headers=as_tenant(tenant)).json()["id"]


def test_create_list_get_incident(client):
    h = as_tenant("t-inc")
    app_id = _app(client, "t-inc", "svc")
    r = client.post("/api/v1/incidents", json={"application_id": app_id, "title": "latency"}, headers=h)
    assert r.status_code == 200
    created = r.json()
    assert created["status"] == "open" and created["severity"] == "warning"

    listed = client.get("/api/v1/incidents", headers=h).json()
    assert [i["id"] for i in listed["items"]] == [created["id"]]
    got = client.get(f"/api/v1/incidents/{created['id']}", headers=h).json()
    assert got["application_id"] == app_id


def test_incident_cross_tenant_is_denied(client):
    app_id = _app(client, "t-inc-a", "svc")
    inc_id = client.post(
        "/api/v1/incidents", json={"application_id": app_id, "title": "x"}, headers=as_tenant("t-inc-a")
    ).json()["id"]
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=as_tenant("t-inc-b")).status_code == 404
    r = client.post(
        f"/api/v1/incidents/{inc_id}/evidence",
        json={"evidence_type": "log", "summary": "s"},
        headers=as_tenant("t-inc-b"),
    )
    assert r.status_code == 404


def test_add_evidence(client):
    h = as_tenant("t-ev")
    app_id = _app(client, "t-ev", "svc")
    inc_id = client.post("/api/v1/incidents", json={"application_id": app_id, "title": "x"}, headers=h).json()["id"]
    r = client.post(f"/api/v1/incidents/{inc_id}/evidence", json={"evidence_type": "log", "summary": "5xx"}, headers=h)
    assert r.status_code == 200
    assert r.json()["incident_id"] == inc_id
