"""The two sample services.

- ``checkout-api``: ``POST /checkout`` reserves stock by calling ``inventory-api`` over HTTP.
- ``inventory-api``: ``POST /reserve``, the dependency.

Both have ``GET /healthz`` and, when chaos is enabled, ``GET``/``POST /chaos``.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import TextIO

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from pydantic import BaseModel, Field

from checkout_app import __version__
from checkout_app.chaos import Chaos, chaos_router
from checkout_app.config import Role, Settings
from checkout_app.logs import configure_logger
from checkout_app.telemetry import Telemetry

# Health checks and chaos switches aren't customer traffic: keep them out of spans and RED metrics.
EXCLUDED_URLS = "healthz,chaos"
INVENTORY_TIMEOUT_SECONDS = 5.0


class Order(BaseModel):
    sku: str = Field("sku-123", min_length=1, max_length=64)
    quantity: int = Field(1, ge=1, le=100)


def _error(status: int, code: str, message: str) -> JSONResponse:
    span = trace.get_current_span()
    # `error.type` is set by the instrumentation (to the status code); this is the app's own reason.
    span.set_attribute("app.error.code", code)
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def create_app(
    settings: Settings,
    telemetry: Telemetry,
    *,
    inventory_transport: httpx.AsyncBaseTransport | None = None,
    log_stream: TextIO | None = None,
) -> FastAPI:
    """Build one service.

    Tests use ``inventory_transport`` to route checkout's calls in-process and ``log_stream`` to
    capture the JSON log lines (stdout by default).
    """
    logger = configure_logger(settings, telemetry, log_stream)
    meter = telemetry.meter_provider.get_meter("checkout_app", __version__)
    chaos = Chaos()
    inventory: httpx.AsyncClient | None = None

    if settings.role is Role.CHECKOUT:
        inventory = httpx.AsyncClient(
            base_url=settings.inventory_url, transport=inventory_transport, timeout=INVENTORY_TIMEOUT_SECONDS
        )
        HTTPXClientInstrumentor.instrument_client(
            inventory, tracer_provider=telemetry.tracer_provider, meter_provider=telemetry.meter_provider
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        logger.info("service started", extra={"role": settings.role.value, "chaos_enabled": settings.chaos_enabled})
        yield
        if inventory is not None:
            await inventory.aclose()

    app = FastAPI(title=settings.service_name, version=settings.service_version, lifespan=lifespan)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": settings.service_name}

    if settings.chaos_enabled:
        app.include_router(chaos_router(chaos))

    if settings.role is Role.CHECKOUT:
        orders = meter.create_counter(
            "checkout.orders", unit="{order}", description="Checkout attempts, by outcome (confirmed or failed)."
        )

        @app.post("/checkout")
        async def checkout(order: Order):
            fields = {"sku": order.sku, "quantity": order.quantity}
            if await chaos.apply():
                orders.add(1, {"outcome": "failed", "reason": "injected"})
                logger.error("checkout failed: injected failure", extra=fields)
                return _error(500, "injected_failure", "Chaos switch failed this checkout.")
            try:
                response = await inventory.post("/reserve", json=order.model_dump())
                response.raise_for_status()
            except httpx.HTTPError as exc:
                orders.add(1, {"outcome": "failed", "reason": "inventory"})
                logger.error("checkout failed: inventory unavailable", extra={**fields, "cause": repr(exc)})
                return _error(502, "inventory_unavailable", "Could not reserve stock.")

            order_id = str(uuid.uuid4())
            orders.add(1, {"outcome": "confirmed", "reason": "none"})
            logger.info("checkout confirmed", extra={**fields, "order_id": order_id})
            return {"order_id": order_id, "status": "confirmed"}

    else:

        @app.post("/reserve")
        async def reserve(order: Order):
            fields = {"sku": order.sku, "quantity": order.quantity}
            if await chaos.apply():
                logger.error("reservation failed: injected failure", extra=fields)
                return _error(500, "injected_failure", "Chaos switch failed this reservation.")
            logger.info("stock reserved", extra=fields)
            return {"reserved": True, **fields}

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=telemetry.tracer_provider,
        meter_provider=telemetry.meter_provider,
        excluded_urls=EXCLUDED_URLS,
        # One span per request, without the per-message ASGI `http send`/`http receive` children.
        exclude_spans=["receive", "send"],
    )
    return app
