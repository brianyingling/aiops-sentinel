"""The detection worker (roadmap Step 5, part 2).

    python -m app.detection.worker            # run a cycle every minute, forever
    python -m app.detection.worker --once     # one cycle, then exit (non-zero if it had errors)

Each cycle, for every organization with registered services, acting as that organization's
SystemContext.detector():

1. list its services, with the identity their telemetry carries (name and environment);
2. apply each service's detection settings (settings.py): skip disabled rules, resolving their
   firing alerts, and use the overridden parameters;
3. run each rule's range queries against Prometheus (PROMETHEUS_URL);
4. evaluate the rules (pure, rules.py);
5. record the findings: DetectionService advances the hysteresis and opens, updates, holds or
   resolves alerts.

If a rule's data can't be fetched, that rule is skipped for that service and nothing it owns
changes: a Prometheus outage never resolves alerts or fires heartbeats. If Prometheus can't be
reached at all, the rest of the cycle is skipped.

Evaluation times are aligned to the interval (`end` = the last whole minute at least
DETECTION_DELAY_SECONDS old), so a restart or a slow cycle judges the same minutes any other run
would, and each minute advances the counters once (DetectionService.record is idempotent per
evaluation time). Run one worker per database all the same: two concurrent ones can race on
opening the same alert.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..database.session import SessionLocal
from ..services.detection import DetectionService, tenants_with_services
from ..tenants.models import SystemContext
from .hysteresis import Transition
from .rules import QuerySpec, Rule, default_rules, selector
from .series import Series, from_prometheus_matrix
from .settings import rules_for

log = logging.getLogger("sentinel.detector")


class PrometheusError(Exception):
    """A query failed (bad response, query error)."""


class PrometheusUnavailable(PrometheusError):
    """Prometheus could not be reached at all."""


class Prometheus:
    """A minimal client for range queries."""

    def __init__(self, base_url: str, *, timeout: float = 10.0, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport)

    def query_range(self, spec: QuerySpec, end: float) -> list[Series]:
        params = {
            "query": spec.promql,
            "start": end - spec.range_seconds,
            "end": end,
            "step": spec.step_seconds,
        }
        try:
            response = self._client.get("/api/v1/query_range", params=params)
        except httpx.TransportError as exc:
            raise PrometheusUnavailable(f"Prometheus unreachable: {exc}") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise PrometheusError(f"HTTP {response.status_code}, not JSON") from exc
        if response.status_code != 200 or body.get("status") != "success":
            raise PrometheusError(f"HTTP {response.status_code}: {body.get('error', 'query failed')}")
        data = body.get("data", {})
        if data.get("resultType") != "matrix":
            raise PrometheusError(f"expected a matrix, got {data.get('resultType')!r}")
        return from_prometheus_matrix(data.get("result", []))

    def close(self) -> None:
        self._client.close()


class Source(Protocol):
    """What the worker needs from a telemetry source: Prometheus, or a fake in tests."""

    def query_range(self, spec: QuerySpec, end: float) -> list[Series]: ...


@dataclass
class CycleReport:
    evaluated_at: float
    services: int = 0
    transitions: list[dict] = field(default_factory=list)  # everything but NONE
    errors: list[str] = field(default_factory=list)

    def as_log(self) -> str:
        return json.dumps(
            {
                "evaluated_at": datetime.fromtimestamp(self.evaluated_at, timezone.utc).isoformat(),
                "services": self.services,
                "transitions": self.transitions,
                "errors": self.errors,
            }
        )


def aligned(now: float, interval: int) -> float:
    return math.floor(now / interval) * interval


def run_cycle(
    db: Session,
    source: Source,
    now: float,
    *,
    rules: Sequence[Rule] | None = None,
    tenant_ids: Iterable[str] | None = None,
    interval: int = 60,
) -> CycleReport:
    """One detection cycle at wall-clock time `now`. `tenant_ids` limits it (tests); default: all."""
    rules = list(rules) if rules is not None else default_rules()
    end = aligned(now, interval)
    evaluated_at = datetime.fromtimestamp(end, timezone.utc)
    report = CycleReport(evaluated_at=end)
    cache: dict[QuerySpec, list[Series]] = {}  # rules share some queries

    def fetch(spec: QuerySpec) -> list[Series]:
        if spec not in cache:
            cache[spec] = source.query_range(spec, end)
        return cache[spec]

    for tenant_id in list(tenant_ids) if tenant_ids is not None else tenants_with_services(db):
        detection = DetectionService(db, SystemContext.detector(tenant_id))
        stored = detection.rule_settings()

        def note(service_name: str, outcomes) -> None:
            for outcome in outcomes:
                if outcome.transition is not Transition.NONE:
                    report.transitions.append(
                        {
                            "tenant_id": tenant_id,
                            "service": service_name,
                            "rule": outcome.rule.value,
                            "dependency": outcome.dependency,
                            "transition": outcome.transition.value,
                            "alert_id": outcome.alert_id,
                        }
                    )

        for service in detection.monitored_services():
            report.services += 1
            sel = selector(service.name, service.environment)
            chosen = rules_for(rules, stored.get(service.service_id, {}))
            report.errors.extend(f"{service.name} {error}" for error in chosen.errors)
            try:
                for disabled in chosen.disabled:
                    note(service.name, detection.disable(service, disabled, evaluated_at))
                last_seen_at = detection.last_seen_at(service.service_id)
                for rule in chosen.active:
                    try:
                        data = {name: fetch(spec) for name, spec in rule.queries(sel).items()}
                    except PrometheusUnavailable:
                        raise  # handled below: stop the cycle
                    except PrometheusError as exc:
                        report.errors.append(f"{service.name} {rule.rule.value}: {exc}")
                        continue
                    findings = rule.evaluate(data, end, sel, last_seen_at=last_seen_at)
                    note(service.name, detection.record(service, rule.rule, findings, evaluated_at))
            except PrometheusUnavailable as exc:
                db.rollback()
                report.errors.append(f"{exc}; skipped the rest of the cycle")
                return report
            except Exception as exc:  # one broken service must not stop detection for the others
                db.rollback()
                log.exception("detection failed for service %s", service.service_id)
                report.errors.append(f"{service.name}: {type(exc).__name__}: {exc}")
    return report


def _sleep_until_next(interval: int, delay: int) -> None:
    """Sleep until `delay` seconds past the next interval boundary."""
    now = time.time()
    time.sleep(aligned(now - delay, interval) + interval + delay - now)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.detection.worker", description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="run one cycle and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per query otherwise
    interval, delay = settings.detection_interval_seconds, settings.detection_delay_seconds
    prometheus = Prometheus(settings.prometheus_url)
    log.info("detector started: prometheus=%s interval=%ss", settings.prometheus_url, interval)
    try:
        while True:
            try:
                with SessionLocal() as db:
                    # Judge the last boundary at least `delay` old, also on the first cycle after
                    # a (re)start, so the minute being judged has been scraped.
                    report = run_cycle(db, prometheus, time.time() - delay, interval=interval)
                (log.warning if report.errors else log.info)("cycle %s", report.as_log())
                failed = bool(report.errors)
            except Exception:  # e.g. the database isn't up or migrated yet: retry next cycle
                log.exception("detection cycle failed")
                failed = True
            if args.once:
                return 1 if failed else 0
            _sleep_until_next(interval, delay)
    finally:
        prometheus.close()


if __name__ == "__main__":
    sys.exit(main())
