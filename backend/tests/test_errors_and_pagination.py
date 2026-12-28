import pytest

from tests.conftest import as_tenant


def _error(r, status, code):
    assert r.status_code == status
    body = r.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    return body["error"]


# --- consistent error shape -------------------------------------------------


def test_missing_tenant_is_401_error_shape(client):
    _error(client.get("/api/v1/applications"), 401, "unauthorized")


def test_service_not_found_error_shape(client):
    err = _error(client.get("/api/v1/applications/nope", headers=as_tenant("t-err")), 404, "not_found")
    assert err["message"] == "Application not found"
    assert "details" not in err


def test_service_conflict_error_shape(client):
    h = as_tenant("t-err-dup")
    client.post("/api/v1/applications", json={"name": "same"}, headers=h)
    _error(client.post("/api/v1/applications", json={"name": "same"}, headers=h), 409, "conflict")


def test_validation_error_shape(client):
    r = client.post("/api/v1/applications", json={"name": ""}, headers=as_tenant("t-err"))
    err = _error(r, 422, "validation_error")
    assert err["details"][0]["loc"] == ["body", "name"]
    assert set(err["details"][0]) == {"loc", "msg", "type"}  # no raw input echoed back


def test_unknown_route_and_method_use_error_shape(client):
    _error(client.get("/api/v1/does-not-exist"), 404, "not_found")
    _error(client.delete("/healthz"), 405, "method_not_allowed")


def test_unhandled_exception_is_generic_500(client, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services import ApplicationService

    def boom(*args, **kwargs):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(ApplicationService, "list", boom)
    r = TestClient(app, raise_server_exceptions=False).get("/api/v1/applications", headers=as_tenant("t-500"))
    err = _error(r, 500, "internal_server_error")
    assert "secret" not in err["message"]


# --- pagination -------------------------------------------------------------


@pytest.fixture()
def five_apps(client):
    h = as_tenant("t-page")
    if client.get("/api/v1/applications", headers=h).json()["total"] == 0:
        for i in range(5):
            assert client.post("/api/v1/applications", json={"name": f"app-{i}"}, headers=h).status_code == 200
    return h


def test_default_page(client, five_apps):
    body = client.get("/api/v1/applications", headers=five_apps).json()
    assert body["total"] == 5 and body["limit"] == 50 and body["offset"] == 0
    assert len(body["items"]) == 5


def test_pages_are_disjoint_and_cover_everything(client, five_apps):
    seen = []
    for offset in (0, 2, 4):
        body = client.get(f"/api/v1/applications?limit=2&offset={offset}", headers=five_apps).json()
        assert body["total"] == 5
        seen += [a["id"] for a in body["items"]]
    assert len(seen) == 5 and len(set(seen)) == 5
    full = [a["id"] for a in client.get("/api/v1/applications", headers=five_apps).json()["items"]]
    assert seen == full  # same order as the unpaged list


def test_offset_past_end_is_empty(client, five_apps):
    body = client.get("/api/v1/applications?offset=10", headers=five_apps).json()
    assert body["items"] == [] and body["total"] == 5


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "limit=abc"])
def test_bad_page_params_are_422(client, five_apps, query):
    _error(client.get(f"/api/v1/applications?{query}", headers=five_apps), 422, "validation_error")


def test_limit_max_is_accepted(client, five_apps):
    assert client.get("/api/v1/applications?limit=100", headers=five_apps).status_code == 200


def test_incidents_are_paginated(client):
    h = as_tenant("t-page-inc")
    app_id = client.post("/api/v1/applications", json={"name": "svc"}, headers=h).json()["id"]
    for i in range(3):
        client.post("/api/v1/incidents", json={"application_id": app_id, "title": f"i{i}"}, headers=h)
    body = client.get("/api/v1/incidents?limit=2", headers=h).json()
    assert body["total"] == 3 and len(body["items"]) == 2
    assert set(body["items"][0]) == {"id", "application_id", "title", "severity", "status"}
