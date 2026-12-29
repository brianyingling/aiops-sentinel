"""CPU and memory of this process, as OpenTelemetry metrics.

Names follow the OpenTelemetry process semantic conventions (``process.cpu.time``,
``process.memory.usage``, ``process.memory.virtual``). Because they go through the service's own
meter provider, they carry the same resource (``service.name``, ``deployment.environment``, ...)
as the HTTP metrics, so one dashboard filter covers both.

This is written here rather than taken from ``opentelemetry-instrumentation-system-metrics``,
whose instrumentor is a process-wide singleton: it attaches to the first meter provider only,
which breaks building two services in one process (as the tests do).
"""

from __future__ import annotations

import psutil
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider

from checkout_app import __version__


def register_process_metrics(meter_provider: MeterProvider) -> None:
    process = psutil.Process()
    meter = meter_provider.get_meter("checkout_app.process", __version__)

    def cpu_time(_: CallbackOptions):
        times = process.cpu_times()
        yield Observation(times.user, {"cpu.mode": "user"})
        yield Observation(times.system, {"cpu.mode": "system"})

    def memory_usage(_: CallbackOptions):
        yield Observation(process.memory_info().rss)

    def memory_virtual(_: CallbackOptions):
        yield Observation(process.memory_info().vms)

    meter.create_observable_counter(
        "process.cpu.time", callbacks=[cpu_time], unit="s", description="CPU time used by the process, by mode."
    )
    meter.create_observable_up_down_counter(
        "process.memory.usage", callbacks=[memory_usage], unit="By", description="Resident memory (RSS)."
    )
    meter.create_observable_up_down_counter(
        "process.memory.virtual", callbacks=[memory_virtual], unit="By", description="Virtual memory."
    )
