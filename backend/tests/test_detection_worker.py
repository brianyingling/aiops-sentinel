"""The detection worker end to end, against a fake telemetry source and the real database.

Each cycle opens a fresh session, as the worker does, so the hysteresis state has to survive in
`detection_tracks`: these tests double as the restart test. The fake answers the rules' PromQL
from a per-minute description of each service, so a test reads as a scenario.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.database.models import Alert, AlertRule, AlertSeverity, AlertState, DetectionTrack, Role
from app.database.session import SessionLocal
from app.detection.rules import ErrorRate, QuerySpec, selector
from app.detection.series import Series
from app.detection.worker import Prometheus, PrometheusError, PrometheusUnavailable, run_cycle
from app.services.detection import DetectionService, MonitoredService
from app.services.errors import ForbiddenError
from app.tenants.models import RequestContext, SystemContext
from tests.conftest import as_tenant, create_app

NOW = 1_800_000_000.0  # a whole minute
MINUTE = 60


@dataclass
class Minute:
    """One minute of one service's telemetry. `None` in place of a Minute: the service is down."""

    requests: float = 120
    errors: float = 0
    slow: float = 0  # requests slower than 1 s (the rest take under 100 ms)
    calls: dict[str, float] = field(default_factory=dict)  # dependency -> outgoing calls
    failures: dict[str, float] = field(default_factory=dict)


Behaviour = Callable[[float], Minute | None]


def healthy(_t: float) -> Minute:
    return Minute()


class FakeSource:
    """Answers the five rules' queries from `behaviours[service_name](minute_end)`."""

    def __init__(self, behaviours: dict[str, Behaviour]):
        self.behaviours = behaviours
        self.queries: list[str] = []

    def query_range(self, spec: QuerySpec, end: float) -> list[Series]:
        self.queries.append(spec.promql)
        name = re.search(r'service_name="([^"]+)"', spec.promql).group(1)
        behaviour = self.behaviours.get(name)
        if behaviour is None:
            return []
        times = [end - MINUTE * k for k in range(spec.range_seconds // MINUTE)][::-1]
        minutes = [(t, behaviour(t)) for t in times]
        alive = [(t, m) for t, m in minutes if m is not None]
        q = spec.promql

        def one(labels, value):
            points = tuple((t, value(m)) for t, m in alive)
            return [Series(labels, points)] if points else []

        if "timestamp(target_info" in q:
            # A live service's last sample is at the end of each minute.
            return [Series({}, tuple((t, t) for t, _ in alive))] if alive else []
        if "_bucket" in q:
            return [
                *one({"le": "0.1"}, lambda m: m.requests - m.slow),
                *one({"le": "1"}, lambda m: m.requests - m.slow),
                *one({"le": "+Inf"}, lambda m: m.requests),
            ]
        if "http_client" in q:
            key = "failures" if "error_type" in q else "calls"
            deps = sorted({d for _, m in alive for d in getattr(m, key)})
            return [
                Series({"server_address": d}, tuple((t, getattr(m, key).get(d, 0.0)) for t, m in alive)) for d in deps
            ]
        if "5.." in q:
            return one({}, lambda m: m.errors)
        return one({}, lambda m: m.requests)


class DownSource:
    def query_range(self, spec, end):
        raise PrometheusUnavailable("connection refused")


def setup_service(client, tenant: str, name: str = "checkout-api") -> tuple[str, str, str]:
    """(tenant_id, application_id, service_id) for a new development application with one service."""
    h = as_tenant(tenant)
    app_id = create_app(client, h, f"app-{uuid.uuid4()}", environment="development").json()["id"]
    r = client.post(f"/api/v1/applications/{app_id}/services", json={"name": name}, headers=h)
    assert r.status_code == 200, r.text
    return h["X-Organization-ID"], app_id, r.json()["id"]


class Clock:
    def __init__(self, source, tenant_id: str, start: float = NOW):
        self.source, self.tenant_id, self.now = source, tenant_id, start

    def cycle(self):
        with SessionLocal() as db:  # a fresh session per cycle, like the worker
            report = run_cycle(db, self.source, self.now + 20, tenant_ids=[self.tenant_id])
        self.now += MINUTE
        return report

    def cycles(self, n: int):
        return [self.cycle() for _ in range(n)]


def alerts(tenant_id: str, rule: AlertRule | None = None) -> list[Alert]:
    with SessionLocal() as db:
        stmt = select(Alert).where(Alert.tenant_id == tenant_id).order_by(Alert.started_at)
        if rule is not None:
            stmt = stmt.where(Alert.rule == rule)
        return list(db.scalars(stmt))


def transitions(report) -> list[tuple[str, str]]:
    return [(t["rule"], t["transition"]) for t in report.transitions]


def utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


def same_time(a: datetime | None, ts: float) -> bool:
    return a is not None and (a if a.tzinfo else a.replace(tzinfo=timezone.utc)) == utc(ts)


# --- lifecycle --------------------------------------------------------------------------------


def errors_after(t0: float, share: float = 0.5) -> Behaviour:
    return lambda t: Minute(errors=120 * share) if t > t0 else Minute()


def test_a_sustained_failure_fires_one_alert_then_updates_it(client):
    tenant_id, app_id, service_id = setup_service(client, "detect-fire")
    clock = Clock(FakeSource({"checkout-api": errors_after(NOW + 5 * MINUTE)}), tenant_id)
    clock.cycles(6)  # 60 minutes of baseline isn't needed for error_rate
    assert alerts(tenant_id) == []

    first, second, third = clock.cycles(3)
    assert transitions(first) == []  # one breach: not yet
    assert ("error_rate", "fire") in transitions(second)
    assert ("error_rate", "update") in transitions(third)

    (alert,) = alerts(tenant_id, AlertRule.ERROR_RATE)
    assert (alert.tenant_id, alert.application_id, alert.service_id) == (tenant_id, app_id, service_id)
    assert alert.state is AlertState.FIRING and alert.dependency == ""
    assert alert.severity is AlertSeverity.CRITICAL  # 50% is more than 4x the 5% threshold
    assert 'service_name="checkout-api"' in alert.query and 'deployment_environment="development"' in alert.query
    assert alert.evidence["requests"] > 0 and alert.evidence["points"]["errors"]
    assert same_time(alert.started_at, NOW + 7 * MINUTE)
    assert same_time(alert.last_evaluated_at, NOW + 8 * MINUTE)


def test_resolves_after_three_clear_cycles(client):
    tenant_id, *_ = setup_service(client, "detect-resolve")
    start, end = NOW + 2 * MINUTE, NOW + 6 * MINUTE

    def blip(t):
        return Minute(errors=60) if start < t <= end else Minute()

    clock = Clock(FakeSource({"checkout-api": blip}), tenant_id)
    reports = clock.cycles(20)
    assert [tr for rep in reports for r, tr in transitions(rep) if r == "error_rate"].count("fire") == 1
    (alert,) = alerts(tenant_id, AlertRule.ERROR_RATE)
    assert alert.state is AlertState.RESOLVED and alert.resolved_at is not None
    # The 5-minute window (t-300, t] still holds the last error minute for 4 more cycles; the
    # 5th cycle after the errors stop is the first clear, and the 3rd clear resolves.
    assert same_time(alert.resolved_at, end + 4 * MINUTE + 3 * MINUTE)
    # The resolved alert keeps the breaching evidence that explains why it fired.
    assert alert.observed_value > 0.05 and "above" in alert.summary


def test_an_outage_holds_the_alert_instead_of_resolving_it(client):
    tenant_id, *_ = setup_service(client, "detect-hold")
    failing_from, dead_from, back_at = NOW + 2 * MINUTE, NOW + 6 * MINUTE, NOW + 30 * MINUTE

    def outage(t):
        if t <= failing_from or t > back_at:
            return Minute()
        if t <= dead_from:
            return Minute(errors=120)
        return Minute(requests=0)  # traffic collapsed: too little data to judge error_rate

    clock = Clock(FakeSource({"checkout-api": outage}), tenant_id)
    clock.cycles(int((back_at - NOW) / MINUTE) - 1)  # up to just before traffic returns
    (alert,) = alerts(tenant_id, AlertRule.ERROR_RATE)
    assert alert.state is AlertState.FIRING
    assert alert.data_missing_since is not None  # held, and it says so

    clock.cycles(12)  # traffic is back and healthy
    (alert,) = alerts(tenant_id, AlertRule.ERROR_RATE)
    assert alert.state is AlertState.RESOLVED and alert.data_missing_since is None


def test_an_alert_keeps_its_worst_observation(client):
    """Errors ramp up to 50%, then fade. The alert must end showing the peak, as critical, not the
    last mild breach on the way down (seen live)."""
    tenant_id, *_ = setup_service(client, "detect-peak")
    shares = [0.08, 0.15, 0.3, 0.5, 0.5, 0.3, 0.15, 0.08]
    start = NOW + 2 * MINUTE

    def ramp(t):
        i = int((t - start) / MINUTE)
        return Minute(errors=120 * shares[i]) if 0 <= i < len(shares) else Minute()

    Clock(FakeSource({"checkout-api": ramp}), tenant_id).cycles(25)
    (alert,) = alerts(tenant_id, AlertRule.ERROR_RATE)
    assert alert.state is AlertState.RESOLVED
    assert alert.severity is AlertSeverity.CRITICAL
    peak = max(sum(shares[i : i + 5]) / 5 for i in range(len(shares)))  # the worst 5-minute window
    assert alert.observed_value == pytest.approx(peak)


def test_counters_survive_between_cycles(client):
    """Every cycle uses a new session, so the breach count from one cycle must come from the table."""
    tenant_id, _, service_id = setup_service(client, "detect-restart")
    clock = Clock(FakeSource({"checkout-api": lambda t: Minute(errors=60)}), tenant_id)
    clock.cycle()
    with SessionLocal() as db:
        track = db.scalar(
            select(DetectionTrack).where(
                DetectionTrack.service_id == service_id, DetectionTrack.rule == AlertRule.ERROR_RATE
            )
        )
        assert (track.breaches, track.clears) == (1, 0)
    assert ("error_rate", "fire") in transitions(clock.cycle())


def test_evaluating_the_same_minute_twice_counts_it_once(client):
    """A restart runs a cycle at once, which may judge the minute the previous run just judged
    (seen live). That minute must not count as a second breach."""
    tenant_id, *_ = setup_service(client, "detect-rerun")
    source = FakeSource({"checkout-api": lambda t: Minute(errors=60)})
    for wall_time in (NOW + 20, NOW + 45, NOW + 59):  # three runs, one evaluation minute
        with SessionLocal() as db:
            assert transitions(run_cycle(db, source, wall_time, tenant_ids=[tenant_id])) == []
    assert alerts(tenant_id) == []
    with SessionLocal() as db:  # the next minute is the second breach
        assert ("error_rate", "fire") in transitions(run_cycle(db, source, NOW + 80, tenant_ids=[tenant_id]))


# --- failures of the data source ----------------------------------------------------------------


def test_prometheus_down_changes_nothing(client):
    tenant_id, _, service_id = setup_service(client, "detect-down")
    clock = Clock(FakeSource({"checkout-api": lambda t: Minute(errors=60)}), tenant_id)
    clock.cycles(3)
    before = [(a.id, a.state, a.last_evaluated_at) for a in alerts(tenant_id)]
    with SessionLocal() as db:
        tracks_before = sorted(
            (t.rule, t.breaches, t.clears)
            for t in db.scalars(select(DetectionTrack).where(DetectionTrack.service_id == service_id))
        )

    clock.source = DownSource()
    reports = clock.cycles(5)
    assert all(len(r.errors) == 1 and "connection refused" in r.errors[0] for r in reports)
    assert [(a.id, a.state, a.last_evaluated_at) for a in alerts(tenant_id)] == before
    with SessionLocal() as db:
        tracks_after = sorted(
            (t.rule, t.breaches, t.clears)
            for t in db.scalars(select(DetectionTrack).where(DetectionTrack.service_id == service_id))
        )
    assert tracks_after == tracks_before


def test_a_failing_query_skips_only_that_rule(client):
    tenant_id, *_ = setup_service(client, "detect-query-error")
    fake = FakeSource({"checkout-api": lambda t: Minute(errors=60)})

    class Broken:
        def query_range(self, spec, end):
            if "_bucket" in spec.promql:
                raise PrometheusError("HTTP 400: parse error")
            return fake.query_range(spec, end)

    clock = Clock(Broken(), tenant_id)
    reports = clock.cycles(2)
    assert all(any("latency_p95" in e for e in r.errors) for r in reports)
    assert [a.rule for a in alerts(tenant_id)] == [AlertRule.ERROR_RATE]


# --- rules that depend on remembered state -------------------------------------------------------


def test_missing_heartbeat_uses_the_remembered_last_seen_time(client):
    tenant_id, *_ = setup_service(client, "detect-heartbeat")
    died = NOW + 3 * MINUTE
    clock = Clock(FakeSource({"checkout-api": lambda t: Minute() if t <= died else None}), tenant_id)
    # Long enough for the last sample to leave the heartbeat query's 10-minute lookback.
    clock.cycles(20)
    (alert,) = alerts(tenant_id, AlertRule.MISSING_HEARTBEAT)
    assert alert.state is AlertState.FIRING and alert.severity is AlertSeverity.CRITICAL
    assert alert.evidence["last_seen_at"] == died
    assert alert.observed_value > 600  # silence measured from the remembered time


def test_a_service_that_never_reported_raises_nothing(client):
    tenant_id, *_ = setup_service(client, "detect-never", name="checkout-worker")
    clock = Clock(FakeSource({}), tenant_id)
    assert all(not r.transitions and not r.errors for r in clock.cycles(5))
    assert alerts(tenant_id) == []


def test_dependency_failures_are_tracked_per_dependency(client):
    tenant_id, *_ = setup_service(client, "detect-deps")
    gone_at = NOW + 8 * MINUTE

    def calls(t):
        deps = {"inventory-api:8000": 60, "payments:443": 60} if t <= gone_at else {"payments:443": 60}
        return Minute(calls=deps, failures={"inventory-api:8000": 30} if t <= gone_at else {})

    clock = Clock(FakeSource({"checkout-api": calls}), tenant_id)
    clock.cycles(5)
    (alert,) = alerts(tenant_id, AlertRule.DEPENDENCY_FAILURE)
    assert alert.dependency == "inventory-api:8000" and alert.state is AlertState.FIRING

    # Checkout stops calling inventory at all: no finding for it, so the alert is held, not resolved.
    clock.cycles(10)
    (alert,) = alerts(tenant_id, AlertRule.DEPENDENCY_FAILURE)
    assert alert.state is AlertState.FIRING and alert.data_missing_since is not None


# --- tenancy and permissions ---------------------------------------------------------------------


def test_the_detector_only_sees_its_own_tenant(client):
    a_tenant, a_app, a_service = setup_service(client, "detect-tenant-a")
    b_tenant, *_ = setup_service(client, "detect-tenant-b")
    with SessionLocal() as db:
        seen = DetectionService(db, SystemContext.detector(a_tenant)).monitored_services()
    assert [(s.service_id, s.application_id, s.environment) for s in seen] == [(a_service, a_app, "development")]

    with SessionLocal() as db:
        run_cycle(db, FakeSource({"checkout-api": lambda t: Minute(errors=60)}), NOW, tenant_ids=[a_tenant])
        run_cycle(db, FakeSource({"checkout-api": lambda t: Minute(errors=60)}), NOW + 60, tenant_ids=[a_tenant])
    assert alerts(a_tenant) and not alerts(b_tenant)


def test_a_detector_cannot_record_into_another_tenants_service(client):
    a_tenant, *_ = setup_service(client, "detect-cross-a")
    _, b_app, b_service = setup_service(client, "detect-cross-b")
    victim = MonitoredService(b_service, b_app, "checkout-api", "development")
    fake = FakeSource({"checkout-api": lambda t: Minute(errors=60)})
    rule = ErrorRate()
    sel = selector("checkout-api", "development")
    data = {n: fake.query_range(s, NOW) for n, s in rule.queries(sel).items()}
    with SessionLocal() as db, pytest.raises(IntegrityError):
        DetectionService(db, SystemContext.detector(a_tenant)).record(
            victim, rule.rule, rule.evaluate(data, NOW, sel), utc(NOW)
        )


@pytest.mark.parametrize("role", list(Role))
def test_no_member_role_can_record_detections(client, role):
    tenant_id, app_id, service_id = setup_service(client, "detect-roles")
    ctx = RequestContext(user_id="u", organization_id=tenant_id, role=role)
    with SessionLocal() as db, pytest.raises(ForbiddenError):
        DetectionService(db, ctx).record(
            MonitoredService(service_id, app_id, "checkout-api", "development"), AlertRule.ERROR_RATE, [], utc(NOW)
        )


def test_system_context_is_never_built_by_the_api():
    api = Path(__file__).resolve().parents[1] / "app" / "api"
    offenders = [p.name for p in api.glob("*.py") if "SystemContext" in p.read_text()]
    assert offenders == []


def test_detection_tracks_reject_unknown_rules(client):
    tenant_id, app_id, service_id = setup_service(client, "detect-track-enum")
    track_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(
            DetectionTrack(
                id=track_id,
                tenant_id=tenant_id,
                application_id=app_id,
                service_id=service_id,
                rule=AlertRule.ERROR_RATE,
                dependency="",
                breaches=0,
                clears=0,
                evaluated_at=utc(NOW),
            )
        )
        db.commit()
        with pytest.raises(IntegrityError):
            db.execute(text("UPDATE detection_tracks SET rule = 'made_up' WHERE id = :id"), {"id": track_id})
            db.commit()


# --- the Prometheus client -------------------------------------------------------------------------


def prometheus(handler) -> Prometheus:
    return Prometheus("http://prom", transport=httpx.MockTransport(handler))


def test_prometheus_client_parses_a_matrix():
    def handler(request):
        assert request.url.path == "/api/v1/query_range"
        assert request.url.params["query"] == "up" and request.url.params["step"] == "60"
        assert float(request.url.params["end"]) - float(request.url.params["start"]) == 300
        body = {
            "status": "success",
            "data": {"resultType": "matrix", "result": [{"metric": {"a": "b"}, "values": [[1, "2"], [61, "NaN"]]}]},
        }
        return httpx.Response(200, json=body)

    (series,) = prometheus(handler).query_range(QuerySpec("up", 300), NOW)
    assert series.labels == {"a": "b"} and series.points == ((1.0, 2.0),)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"status": "error", "error": "parse error"}),
        httpx.Response(200, json={"status": "success", "data": {"resultType": "vector", "result": []}}),
        httpx.Response(502, text="bad gateway"),
    ],
)
def test_prometheus_client_reports_query_failures(response):
    with pytest.raises(PrometheusError) as excinfo:
        prometheus(lambda request: response).query_range(QuerySpec("up", 300), NOW)
    assert not isinstance(excinfo.value, PrometheusUnavailable)


def test_prometheus_client_reports_an_unreachable_server():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(PrometheusUnavailable):
        prometheus(handler).query_range(QuerySpec("up", 300), NOW)
