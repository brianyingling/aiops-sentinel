"""The alerts API (Step 5, part 3a): listing, filters, detail and telemetry links."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.database.models import AlertRule, AlertSeverity, AlertState
from app.detection.links import telemetry_links, time_range, trace_query
from app.main import app
from tests.conftest import as_tenant, create_app, insert_alert

T0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def world():
    client = TestClient(app)
    owner = as_tenant(f"alerts-{uuid.uuid4()}")
    org = owner["X-Organization-ID"]
    app_id = create_app(client, owner, f"alerts-app-{uuid.uuid4()}", environment="staging").json()["id"]
    other_app = create_app(client, owner, f"alerts-other-{uuid.uuid4()}").json()["id"]
    svc = lambda a, n: client.post(f"/api/v1/applications/{a}/services", json={"name": n}, headers=owner).json()["id"]  # noqa: E731
    checkout, inventory, worker = svc(app_id, "checkout-api"), svc(app_id, "inventory-api"), svc(other_app, "worker")

    ids = {
        "errors": insert_alert(org, app_id, checkout, started_at=T0),
        "latency": insert_alert(
            org,
            app_id,
            inventory,
            rule=AlertRule.LATENCY_P95,
            severity=AlertSeverity.CRITICAL,
            observed_value=1.2,
            threshold=0.5,
            started_at=T0 + timedelta(minutes=10),
        ),
        "dependency": insert_alert(
            org,
            app_id,
            checkout,
            rule=AlertRule.DEPENDENCY_FAILURE,
            dependency="inventory-api",
            threshold=0.1,
            started_at=T0 + timedelta(minutes=20),
        ),
        "heartbeat": insert_alert(
            org,
            other_app,
            worker,
            rule=AlertRule.MISSING_HEARTBEAT,
            state=AlertState.RESOLVED,
            threshold=120,
            started_at=T0 + timedelta(minutes=30),
            resolved_at=T0 + timedelta(minutes=35),
        ),
    }
    return {
        "owner": owner,
        "app_id": app_id,
        "other_app": other_app,
        "checkout": checkout,
        "inventory": inventory,
        "ids": ids,
    }


def _ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


def test_list_is_newest_first(client, world):
    r = client.get("/api/v1/alerts", headers=world["owner"])
    ids = world["ids"]
    assert _ids(r) == [ids["heartbeat"], ids["dependency"], ids["latency"], ids["errors"]]
    assert r.json()["total"] == 4


def test_list_paginates(client, world):
    r = client.get("/api/v1/alerts", params={"limit": 2, "offset": 1}, headers=world["owner"])
    assert _ids(r) == [world["ids"]["dependency"], world["ids"]["latency"]]
    assert r.json()["total"] == 4


@pytest.mark.parametrize(
    "params,expected",
    [
        ({"state": "firing"}, ["dependency", "latency", "errors"]),
        ({"state": "resolved"}, ["heartbeat"]),
        ({"rule": "latency_p95"}, ["latency"]),
        ({"application_id": "other_app"}, ["heartbeat"]),
        ({"service_id": "checkout"}, ["dependency", "errors"]),
        ({"service_id": "checkout", "rule": "error_rate"}, ["errors"]),
        ({"service_id": str(uuid.uuid4())}, []),
    ],
)
def test_list_filters(client, world, params, expected):
    params = {k: world.get(v, v) for k, v in params.items()}
    r = client.get("/api/v1/alerts", params=params, headers=world["owner"])
    assert _ids(r) == [world["ids"][name] for name in expected]
    assert r.json()["total"] == len(expected)


@pytest.mark.parametrize("params", [{"state": "open"}, {"rule": "cpu"}])
def test_unknown_filter_values_are_422(client, world, params):
    r = client.get("/api/v1/alerts", params=params, headers=world["owner"])
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_list_item_shape(client, world):
    item = client.get("/api/v1/alerts", params={"rule": "latency_p95"}, headers=world["owner"]).json()["items"][0]
    assert item["service_name"] == "inventory-api"
    assert item["environment"] == "staging"
    assert item["severity"] == "critical"
    assert item["dependency"] == ""
    assert item["resolved_at"] is None
    assert datetime.fromisoformat(item["started_at"]) == T0 + timedelta(minutes=10)  # timezone-aware
    assert "evidence" not in item  # detail only
    assert set(item["links"]) == {"dashboard", "explore", "prometheus", "traces"}


def test_detail_includes_evidence(client, world):
    r = client.get(f"/api/v1/alerts/{world['ids']['errors']}", headers=world["owner"])
    assert r.status_code == 200, r.text
    assert r.json()["evidence"] == {"requests": 600, "errors": 72}
    assert r.json()["rule"] == "error_rate"


def test_unknown_alert_is_404(client, world):
    r = client.get(f"/api/v1/alerts/{uuid.uuid4()}", headers=world["owner"])
    assert r.status_code == 404
    assert r.json()["error"]["message"] == "Alert not found"


def test_viewer_can_read_alerts(client, world):
    viewer = f"viewer-{uuid.uuid4()}"
    client.post("/api/v1/members", json={"user": viewer, "role": "viewer"}, headers=world["owner"])
    headers = {"X-User-ID": viewer, "X-Organization-ID": world["owner"]["X-Organization-ID"]}
    assert client.get(f"/api/v1/alerts/{world['ids']['errors']}", headers=headers).status_code == 200


def test_resolved_alert_links_cover_lead_up_to_resolution(client, world):
    item = client.get(f"/api/v1/alerts/{world['ids']['heartbeat']}", headers=world["owner"]).json()
    query = parse_qs(urlsplit(item["links"]["dashboard"]).query)
    assert query["var-service"] == ["worker"]
    assert query["var-env"] == ["production"]
    start, end = T0 + timedelta(minutes=15), T0 + timedelta(minutes=35)  # started - 15 min .. resolved
    assert query["from"] == [str(int(start.timestamp() * 1000))]
    assert query["to"] == [str(int(end.timestamp() * 1000))]
    assert item["links"]["traces"] is None  # a silent service has no requests to trace


# --- link builder (pure) -------------------------------------------------------------


def _links(**overrides):
    args = dict(
        rule=AlertRule.ERROR_RATE,
        service_name="checkout-api",
        environment="development",
        dependency="",
        threshold=0.05,
        query='sum(increase(x{service_name="checkout-api"}[1m]))',
        started_at=T0,
        resolved_at=None,
        now=T0 + timedelta(minutes=30),
        grafana_url="http://grafana.test/",
        prometheus_url="http://prom.test",
    )
    return telemetry_links(**{**args, **overrides})


def _pane(url: str) -> dict:
    parts = urlsplit(url)
    assert parts.path == "/explore"
    return json.loads(parse_qs(parts.query)["panes"][0])["alert"]


def test_firing_alert_range_ends_now():
    start, end = time_range(T0, None, T0 + timedelta(minutes=30))
    assert (start, end) == (T0 - timedelta(minutes=15), T0 + timedelta(minutes=30))


def test_range_is_never_shorter_than_the_lead_up():
    start, end = time_range(T0, T0, T0)
    assert end - start == timedelta(minutes=15)


def test_naive_times_are_treated_as_utc():
    assert time_range(T0.replace(tzinfo=None), None, T0) == time_range(T0, None, T0)


def test_explore_link_runs_the_alert_query_over_the_range():
    links = _links()
    assert links["dashboard"].startswith("http://grafana.test/d/sentinel-service-overview?")
    pane = _pane(links["explore"])
    assert pane["datasource"] == "prometheus"
    assert pane["queries"][0]["expr"] == 'sum(increase(x{service_name="checkout-api"}[1m]))'
    assert pane["range"] == {
        "from": str(int((T0 - timedelta(minutes=15)).timestamp() * 1000)),
        "to": str(int((T0 + timedelta(minutes=30)).timestamp() * 1000)),
    }


def test_prometheus_link():
    parts = urlsplit(_links()["prometheus"])
    query = parse_qs(parts.query)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "http://prom.test/graph"
    assert query["g0.expr"] == ['sum(increase(x{service_name="checkout-api"}[1m]))']
    assert query["g0.range_input"] == ["45m"]
    assert query["g0.end_input"] == ["2027-01-01 12:30:00"]


def test_traces_link_searches_tempo():
    pane = _pane(_links()["traces"])
    assert pane["datasource"] == "tempo"
    assert pane["queries"][0]["queryType"] == "traceql"
    assert pane["queries"][0]["query"] == (
        '{ resource.service.name = "checkout-api" && resource.deployment.environment = "development"'
        " && kind = server && status = error }"
    )


def test_trace_queries_per_rule():
    q = lambda rule, **kw: trace_query(rule, "checkout-api", "development", kw.get("dep", ""), kw.get("t", 0.5))  # noqa: E731
    assert "duration > 500ms" in q(AlertRule.LATENCY_P95)
    assert "kind = server" in q(AlertRule.LATENCY_P95)
    dependency = q(AlertRule.DEPENDENCY_FAILURE, dep="inventory-api", t=0.1)
    assert 'kind = client && span.server.address = "inventory-api" && status = error' in dependency
    assert q(AlertRule.MISSING_HEARTBEAT) is None
    assert q(AlertRule.TRAFFIC_DROP) is None


def test_trace_query_escapes_names():
    q = trace_query(AlertRule.ERROR_RATE, 'we"ird', "development", "", 0.05)
    assert 'resource.service.name = "we\\"ird"' in q
