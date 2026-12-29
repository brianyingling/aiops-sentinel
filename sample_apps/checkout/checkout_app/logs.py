"""Structured logging: JSON lines on stdout, and the same records exported over OTLP.

Every line carries the service identity and, inside a request, the active ``trace_id`` and
``span_id``, so a log line can be joined to its trace.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import TextIO

from opentelemetry import trace
from opentelemetry.instrumentation.logging.handler import LoggingHandler

from checkout_app.config import Settings
from checkout_app.telemetry import Telemetry

# Attributes every LogRecord has; anything else came from `extra=` and is logged as a field.
_STANDARD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


def trace_fields() -> dict[str, str]:
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return {}
    return {"trace_id": format(ctx.trace_id, "032x"), "span_id": format(ctx.span_id, "016x")}


class JsonFormatter(logging.Formatter):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._identity = {
            "service.name": settings.service_name,
            "service.version": settings.service_version,
            "deployment.environment": settings.deployment_environment,
        }

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **self._identity,
            **trace_fields(),
        }
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD_ATTRS and not k.startswith("otel")})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logger(settings: Settings, telemetry: Telemetry, stream: TextIO | None = None) -> logging.Logger:
    """A logger for one service, writing JSON to ``stream`` (stdout) and OTLP via its logger provider."""
    logger = logging.getLogger(f"checkout_app.{settings.service_name}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    console = logging.StreamHandler(stream or sys.stdout)
    console.setFormatter(JsonFormatter(settings))
    logger.addHandler(console)
    logger.addHandler(LoggingHandler(logger_provider=telemetry.logger_provider))
    return logger
