"""OpenTelemetry setup, done explicitly in code rather than with the ``opentelemetry-instrument`` wrapper.

Each service gets its own tracer, meter and logger providers, all sharing one resource, so the
three signals carry the same service identity. The providers are passed to the instrumentation
explicitly instead of being installed as globals, which lets tests build both services in one
process with in-memory exporters.
"""

from __future__ import annotations

import os

# Emit the stable HTTP semantic conventions (e.g. `http.server.request.duration`, in seconds)
# rather than the old experimental ones. The instrumentation reads this once, on first use.
os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")

import uuid  # noqa: E402
from dataclasses import dataclass  # noqa: E402

from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter  # noqa: E402
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter  # noqa: E402
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter  # noqa: E402
from opentelemetry.sdk.logs import LoggerProvider  # noqa: E402
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor, LogRecordExporter  # noqa: E402
from opentelemetry.sdk.metrics import MeterProvider  # noqa: E402
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader  # noqa: E402
from opentelemetry.sdk.resources import Resource  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter  # noqa: E402

from checkout_app.config import Settings  # noqa: E402
from checkout_app.process_metrics import register_process_metrics  # noqa: E402

METRIC_EXPORT_INTERVAL_MS = 10_000


@dataclass(frozen=True)
class Telemetry:
    resource: Resource
    tracer_provider: TracerProvider
    meter_provider: MeterProvider
    logger_provider: LoggerProvider


def build_resource(settings: Settings) -> Resource:
    # Resource.create also adds the SDK's telemetry.sdk.* attributes and anything in
    # OTEL_RESOURCE_ATTRIBUTES. Whatever a sender sets is untrusted: the collector drops tenant
    # attributes, because tenant identity comes from the ingestion credential, not from telemetry.
    return Resource.create(
        {
            "service.name": settings.service_name,
            "service.version": settings.service_version,
            "deployment.environment": settings.deployment_environment,
            "service.instance.id": str(uuid.uuid4()),
        }
    )


def create_telemetry(
    settings: Settings,
    *,
    span_processor_factory,
    span_exporter: SpanExporter,
    metric_reader: MetricReader,
    log_processor_factory,
    log_exporter: LogRecordExporter,
) -> Telemetry:
    resource = build_resource(settings)
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(span_processor_factory(span_exporter))
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    register_process_metrics(meter_provider)
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(log_processor_factory(log_exporter))
    return Telemetry(resource, tracer_provider, meter_provider, logger_provider)


def otlp_telemetry(settings: Settings) -> Telemetry:
    """Batched OTLP/gRPC export of all three signals.

    The exporters read the standard ``OTEL_EXPORTER_OTLP_ENDPOINT`` (Compose sets
    ``http://otel-collector:4317``; the ``http`` scheme means no TLS).
    """
    return create_telemetry(
        settings,
        span_processor_factory=BatchSpanProcessor,
        span_exporter=OTLPSpanExporter(),
        metric_reader=PeriodicExportingMetricReader(OTLPMetricExporter(), METRIC_EXPORT_INTERVAL_MS),
        log_processor_factory=BatchLogRecordProcessor,
        log_exporter=OTLPLogExporter(),
    )
