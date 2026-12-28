"""Both services in one process, each with its own in-memory exporters.

checkout-api reaches inventory-api through an in-process ``httpx.ASGITransport``
(``NetworkBoundaryTransport``), so the HTTP call and the trace context it carries are real, but
no network or collector is needed.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import context as otel_context
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from checkout_app.app import create_app
from checkout_app.config import Role, Settings
from checkout_app.telemetry import create_telemetry


@dataclass
class Service:
    settings: Settings
    app: FastAPI
    spans: InMemorySpanExporter
    metrics: InMemoryMetricReader
    logs: InMemoryLogRecordExporter
    stdout: io.StringIO = field(default_factory=io.StringIO)

    def json_lines(self) -> list[dict]:
        return [json.loads(line) for line in self.stdout.getvalue().splitlines()]

    def metric_points(self, name: str) -> list:
        """Data points of the named metric, from one collection."""
        data = self.metrics.get_metrics_data()
        if data is None:
            return []
        return [
            point
            for rm in data.resource_metrics
            for sm in rm.scope_metrics
            for metric in sm.metrics
            if metric.name == name
            for point in metric.data.data_points
        ]


def build_service(role: Role, *, transport: httpx.AsyncBaseTransport | None = None, **settings) -> Service:
    settings = Settings(role=role, service_name=f"{role}-api", deployment_environment="staging", **settings)
    spans, metrics, logs = InMemorySpanExporter(), InMemoryMetricReader(), InMemoryLogRecordExporter()
    telemetry = create_telemetry(
        settings,
        span_processor_factory=SimpleSpanProcessor,
        span_exporter=spans,
        metric_reader=metrics,
        log_processor_factory=SimpleLogRecordProcessor,
        log_exporter=logs,
    )
    stdout = io.StringIO()
    app = create_app(settings, telemetry, inventory_transport=transport, log_stream=stdout)
    return Service(settings, app, spans, metrics, logs, stdout)


class NetworkBoundaryTransport(httpx.ASGITransport):
    """An in-process call that, like a real network hop, doesn't share the caller's OTel context.

    Without this, inventory would see checkout's client span as its current span through
    contextvars. Then it would record an INTERNAL span instead of a SERVER span, and the test
    wouldn't prove that the trace context crossed in the HTTP headers.
    """

    async def handle_async_request(self, request):
        token = otel_context.attach(otel_context.Context())
        try:
            return await super().handle_async_request(request)
        finally:
            otel_context.detach(token)


@dataclass
class Stack:
    checkout: Service
    inventory: Service
    client: TestClient  # talks to checkout-api

    def inventory_client(self) -> TestClient:
        return TestClient(self.inventory.app)


@pytest.fixture
def stack():
    inventory = build_service(Role.INVENTORY, chaos_enabled=True)
    checkout = build_service(
        Role.CHECKOUT,
        chaos_enabled=True,
        inventory_url="http://inventory-api",
        transport=NetworkBoundaryTransport(app=inventory.app),
    )
    with TestClient(checkout.app) as client:
        yield Stack(checkout, inventory, client)
