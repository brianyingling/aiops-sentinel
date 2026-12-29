import time

import httpx
import pytest
from fastapi.testclient import TestClient

from checkout_app.config import Role

from .conftest import build_service


def test_chaos_starts_off_and_can_be_read(stack):
    assert stack.client.get("/chaos").json() == {"latency_ms": 0, "error_rate": 0.0}


def test_injected_checkout_failure(stack):
    stack.client.post("/chaos", json={"error_rate": 1})
    response = stack.client.post("/checkout", json={})
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "injected_failure"
    # It failed before calling inventory.
    assert stack.inventory.spans.get_finished_spans() == ()

    stack.client.post("/chaos", json={})
    assert stack.client.post("/checkout", json={}).status_code == 200


def test_inventory_failure_surfaces_as_502(stack):
    stack.inventory_client().post("/chaos", json={"error_rate": 1})
    response = stack.client.post("/checkout", json={})
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "inventory_unavailable"

    (point,) = stack.checkout.metric_points("checkout.orders")
    assert point.attributes == {"outcome": "failed", "reason": "inventory"}
    (line,) = [line for line in stack.checkout.json_lines() if line["level"] == "ERROR"]
    assert line["message"] == "checkout failed: inventory unavailable" and "500" in line["cause"]


def test_latency_is_added(stack):
    stack.client.post("/chaos", json={"latency_ms": 200})
    started = time.monotonic()
    assert stack.client.post("/checkout", json={}).status_code == 200
    assert time.monotonic() - started >= 0.2

    (point,) = stack.checkout.metric_points("http.server.request.duration")
    assert point.sum >= 0.2  # seconds


def test_inventory_latency_shows_in_checkout(stack):
    stack.inventory_client().post("/chaos", json={"latency_ms": 200})
    stack.client.post("/checkout", json={})
    (point,) = stack.checkout.metric_points("http.client.request.duration")
    assert point.sum >= 0.2


@pytest.mark.parametrize(
    "body", [{"latency_ms": -1}, {"latency_ms": 30_001}, {"error_rate": 1.5}, {"error_rate": -0.1}]
)
def test_chaos_values_are_validated(stack, body):
    assert stack.client.post("/chaos", json=body).status_code == 422
    assert stack.client.get("/chaos").json() == {"latency_ms": 0, "error_rate": 0.0}


def test_chaos_routes_absent_unless_enabled():
    service = build_service(Role.INVENTORY)
    client = TestClient(service.app)
    assert client.get("/chaos").status_code == 404
    assert client.post("/chaos", json={"error_rate": 1}).status_code == 404
    assert client.post("/reserve", json={}).status_code == 200


def test_unreachable_inventory_is_a_502():
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    service = build_service(Role.CHECKOUT, inventory_url="http://inventory-api", transport=httpx.MockTransport(refuse))
    with TestClient(service.app) as client:
        assert client.post("/checkout", json={}).status_code == 502
