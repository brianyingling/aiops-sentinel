"""The five threshold rules (roadmap Step 5, part 1).

Each rule says which PromQL range queries it needs (`queries`) and turns their results into
findings (`evaluate`). Queries return per-minute values: `increase(...[1m])` sampled every 60s.
A rule only counts points inside its own window, so the caller may fetch a little more.

A finding is BREACH, CLEAR or INSUFFICIENT_DATA. INSUFFICIENT_DATA means there is too little
traffic (or no history) to judge. The hysteresis treats it as clear while nothing is firing, and
holds a firing alert (see hysteresis.py), so an alert can't resolve just because its evidence
went away.

Every rule has the same `evaluate(data, now, sel, *, last_seen_at=None)`. `sel` is the
service's label selector (used to report the exact query). `last_seen_at` is the service's last
known telemetry time from earlier cycles, used only by MissingHeartbeat.

Thresholds are defaults. Per-service overrides come with the alerts API (part 3).
"""

from __future__ import annotations

import enum
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from ..database.models import AlertRule, AlertSeverity
from .series import Series, histogram_quantile, median, total

STEP_SECONDS = 60
SERVER_REQUESTS = "http_server_request_duration_seconds"
CLIENT_REQUESTS = "http_client_request_duration_seconds"


def selector(service_name: str, environment: str) -> str:
    """The label matchers that pick one registered service's series (the identity labels the
    collector puts on every series: see infrastructure/observability/otel-collector.yml)."""
    return f'service_name="{_escape(service_name)}", deployment_environment="{_escape(environment)}"'


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class Status(enum.StrEnum):
    BREACH = "breach"
    CLEAR = "clear"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass(frozen=True)
class QuerySpec:
    promql: str
    range_seconds: int  # how far back to query, ending at the evaluation time
    step_seconds: int = STEP_SECONDS


@dataclass(frozen=True)
class Finding:
    rule: AlertRule
    status: Status
    summary: str  # one sentence a person can check against the evidence
    observed_value: float | None
    threshold: float
    window_seconds: int
    query: str  # the main PromQL behind observed_value
    severity: AlertSeverity = AlertSeverity.WARNING
    dependency: str = ""
    evidence: dict = field(default_factory=dict)

    @property
    def breached(self) -> bool:
        return self.status is Status.BREACH


Data = Mapping[str, list[Series]]  # query name -> result


def _points(series: list[Series], start: float, end: float) -> list[list[float]]:
    """Evidence form: [[t, v], ...] summed across series per timestamp, rounded for storage."""
    by_time: dict[float, float] = {}
    for s in series:
        for t, v in s.within(start, end):
            by_time[t] = by_time.get(t, 0.0) + v
    return [[t, round(v, 6)] for t, v in sorted(by_time.items())]


@dataclass(frozen=True)
class ErrorRate:
    """Share of server requests answered with a 5xx status."""

    threshold: float = 0.05
    min_requests: float = 20
    window_seconds: int = 300
    critical_multiplier: float = 4

    rule = AlertRule.ERROR_RATE

    def queries(self, sel: str) -> dict[str, QuerySpec]:
        base = f"{SERVER_REQUESTS}_count{{{sel}"
        return {
            "requests": QuerySpec(f"sum(increase({base}}}[1m]))", self.window_seconds),
            "errors": QuerySpec(f'sum(increase({base}, http_response_status_code=~"5.."}}[1m]))', self.window_seconds),
        }

    def evaluate(self, data: Data, now: float, sel: str, *, last_seen_at: float | None = None) -> list[Finding]:
        start = now - self.window_seconds
        requests = total(data.get("requests", []), start, now)
        errors = total(data.get("errors", []), start, now)
        evidence = {
            "requests": round(requests, 3),
            "errors": round(errors, 3),
            "points": {name: _points(data.get(name, []), start, now) for name in ("requests", "errors")},
        }
        query = self.queries(sel)["errors"].promql
        common = dict(threshold=self.threshold, window_seconds=self.window_seconds, query=query, evidence=evidence)
        if requests < self.min_requests:
            return [
                Finding(
                    self.rule,
                    Status.INSUFFICIENT_DATA,
                    f"{requests:.0f} requests in the window, fewer than the {self.min_requests:.0f} needed to judge.",
                    None,
                    **common,
                )
            ]
        ratio = errors / requests
        breached = ratio > self.threshold
        severity = (
            AlertSeverity.CRITICAL if ratio > self.threshold * self.critical_multiplier else AlertSeverity.WARNING
        )
        summary = (
            f"{ratio:.1%} of {requests:.0f} requests failed with a 5xx status "
            f"({'above' if breached else 'within'} the {self.threshold:.1%} threshold)."
        )
        if breached and severity is AlertSeverity.CRITICAL:
            summary += f" Critical: more than {self.critical_multiplier:g}x the threshold."
        return [
            Finding(self.rule, Status.BREACH if breached else Status.CLEAR, summary, ratio, severity=severity, **common)
        ]


@dataclass(frozen=True)
class LatencyP95:
    """95th percentile of server request duration, computed from the histogram buckets."""

    threshold_seconds: float = 0.5
    min_requests: float = 20
    window_seconds: int = 300
    quantile: float = 0.95

    rule = AlertRule.LATENCY_P95

    def queries(self, sel: str) -> dict[str, QuerySpec]:
        promql = f"sum by (le) (increase({SERVER_REQUESTS}_bucket{{{sel}}}[1m]))"
        return {"buckets": QuerySpec(promql, self.window_seconds)}

    def evaluate(self, data: Data, now: float, sel: str, *, last_seen_at: float | None = None) -> list[Finding]:
        start = now - self.window_seconds
        buckets: dict[float, float] = {}
        for s in data.get("buckets", []):
            bound = float(s.labels["le"])  # "+Inf" parses as inf
            buckets[bound] = buckets.get(bound, 0.0) + total([s], start, now)
        requests = buckets.get(math.inf, 0.0)
        p = histogram_quantile(self.quantile, buckets)
        label = f"p{self.quantile * 100:g}"
        evidence = {
            "requests": round(requests, 3),
            "buckets": {("+Inf" if b == math.inf else f"{b:g}"): round(c, 3) for b, c in sorted(buckets.items())},
        }
        common = dict(
            threshold=self.threshold_seconds,
            window_seconds=self.window_seconds,
            query=self.queries(sel)["buckets"].promql,
            evidence=evidence,
        )
        if requests < self.min_requests or p is None:
            return [
                Finding(
                    self.rule,
                    Status.INSUFFICIENT_DATA,
                    f"{requests:.0f} requests in the window, fewer than the {self.min_requests:.0f} needed to judge.",
                    None,
                    **common,
                )
            ]
        breached = p > self.threshold_seconds
        summary = (
            f"{label} latency was {p * 1000:.0f} ms over {requests:.0f} requests "
            f"({'above' if breached else 'within'} the {self.threshold_seconds * 1000:.0f} ms threshold)."
        )
        return [Finding(self.rule, Status.BREACH if breached else Status.CLEAR, summary, p, **common)]


@dataclass(frozen=True)
class TrafficDrop:
    """Recent request rate compared with the median per-minute rate of the hour before it.

    Missing minutes in the recent window count as zero traffic (a service that stops reporting
    sends nothing). The baseline needs at least half of its minutes present, so a service that
    just started isn't judged against an hour it wasn't running.

    Without a usable baseline the rule can't call a drop, but it can still see traffic: a recent
    rate of at least `min_baseline_rps` is CLEAR rather than INSUFFICIENT_DATA. Otherwise a firing
    alert would be held for up to an hour after traffic came back, until the baseline refilled.
    """

    drop_ratio: float = 0.5
    recent_seconds: int = 600
    baseline_seconds: int = 3600
    min_baseline_rps: float = 0.1

    rule = AlertRule.TRAFFIC_DROP

    def queries(self, sel: str) -> dict[str, QuerySpec]:
        promql = f"sum(increase({SERVER_REQUESTS}_count{{{sel}}}[1m]))"
        return {"requests": QuerySpec(promql, self.recent_seconds + self.baseline_seconds)}

    def evaluate(self, data: Data, now: float, sel: str, *, last_seen_at: float | None = None) -> list[Finding]:
        series = data.get("requests", [])
        recent_start = now - self.recent_seconds
        baseline_start = recent_start - self.baseline_seconds
        recent_rps = total(series, recent_start, now) / self.recent_seconds
        baseline_minutes = [v / STEP_SECONDS for _, v in _points(series, baseline_start, recent_start)]
        baseline_rps = median(baseline_minutes) if baseline_minutes else 0.0
        limit = baseline_rps * self.drop_ratio
        evidence = {
            "recent_rps": round(recent_rps, 4),
            "baseline_median_rps": round(baseline_rps, 4),
            "baseline_minutes": len(baseline_minutes),
            "recent_points": _points(series, recent_start, now),
        }
        common = dict(
            threshold=limit,
            window_seconds=self.recent_seconds,
            query=self.queries(sel)["requests"].promql,
            evidence=evidence,
        )
        needed_minutes = self.baseline_seconds // STEP_SECONDS // 2
        no_baseline = None
        if len(baseline_minutes) < needed_minutes:
            no_baseline = f"Only {len(baseline_minutes)} minutes of baseline history; {needed_minutes} needed."
        elif baseline_rps < self.min_baseline_rps:
            no_baseline = (
                f"Baseline traffic is {baseline_rps:.3f} req/s, below the {self.min_baseline_rps:g} req/s "
                "needed to judge a drop."
            )
        if no_baseline:
            if recent_rps >= self.min_baseline_rps:
                summary = f"{no_baseline} Traffic is flowing ({recent_rps:.2f} req/s), so there is no drop to report."
                return [Finding(self.rule, Status.CLEAR, summary, recent_rps, **common)]
            return [Finding(self.rule, Status.INSUFFICIENT_DATA, no_baseline, None, **common)]
        breached = recent_rps < limit
        summary = (
            f"Traffic over the last {self.recent_seconds // 60} min was {recent_rps:.2f} req/s against a baseline "
            f"median of {baseline_rps:.2f} req/s ({'below' if breached else 'above'} the "
            f"{self.drop_ratio:.0%} floor of {limit:.2f} req/s)."
        )
        return [Finding(self.rule, Status.BREACH if breached else Status.CLEAR, summary, recent_rps, **common)]


@dataclass(frozen=True)
class MissingHeartbeat:
    """Time since the service last reported anything.

    `target_info` exists for every resource that sends metrics, and `timestamp()` gives the time
    of its last sample. A service that has never reported is INSUFFICIENT_DATA, not an alert. The
    caller passes `last_seen_at` from earlier cycles, because after Prometheus' lookback the dead
    series disappears from query results altogether.
    """

    timeout_seconds: int = 120
    lookback_seconds: int = 600

    rule = AlertRule.MISSING_HEARTBEAT

    def queries(self, sel: str) -> dict[str, QuerySpec]:
        return {"last_sample": QuerySpec(f"max(timestamp(target_info{{{sel}}}))", self.lookback_seconds)}

    def evaluate(self, data: Data, now: float, sel: str, *, last_seen_at: float | None = None) -> list[Finding]:
        samples = [v for s in data.get("last_sample", []) for _, v in s.within(now - self.lookback_seconds, now)]
        candidates = [t for t in [*samples, last_seen_at] if t is not None]
        seen = max(candidates) if candidates else None
        common = dict(
            threshold=self.timeout_seconds,
            window_seconds=self.lookback_seconds,
            query=self.queries(sel)["last_sample"].promql,
        )
        if seen is None:
            return [
                Finding(
                    self.rule,
                    Status.INSUFFICIENT_DATA,
                    "The service has never reported telemetry, so there is no heartbeat to miss.",
                    None,
                    evidence={"last_seen_at": None},
                    **common,
                )
            ]
        silence = max(0.0, now - seen)
        breached = silence > self.timeout_seconds
        summary = (
            f"Last telemetry {silence:.0f} s ago "
            f"({'more' if breached else 'less'} than the {self.timeout_seconds} s timeout)."
        )
        return [
            Finding(
                self.rule,
                Status.BREACH if breached else Status.CLEAR,
                summary,
                silence,
                severity=AlertSeverity.CRITICAL,
                evidence={"last_seen_at": seen},
                **common,
            )
        ]


@dataclass(frozen=True)
class DependencyFailure:
    """Share of outgoing HTTP calls to each dependency that failed, i.e. got an error response
    (the instrumentation sets `error_type`). One finding per dependency.

    Calls that never connect (the dependency is down) are not recorded by the httpx
    instrumentation at all, so they don't show here: the caller's error_rate and the
    dependency's missing_heartbeat report that case (seen live in part 2)."""

    threshold: float = 0.10
    min_calls: float = 20
    window_seconds: int = 300

    rule = AlertRule.DEPENDENCY_FAILURE

    def queries(self, sel: str) -> dict[str, QuerySpec]:
        base = f"{CLIENT_REQUESTS}_count{{{sel}"
        return {
            "calls": QuerySpec(f"sum by (server_address) (increase({base}}}[1m]))", self.window_seconds),
            "failures": QuerySpec(
                f'sum by (server_address) (increase({base}, error_type!=""}}[1m]))', self.window_seconds
            ),
        }

    def evaluate(self, data: Data, now: float, sel: str, *, last_seen_at: float | None = None) -> list[Finding]:
        start = now - self.window_seconds
        query = self.queries(sel)["failures"].promql

        def by_dependency(name: str) -> dict[str, list[Series]]:
            grouped: dict[str, list[Series]] = {}
            for s in data.get(name, []):
                grouped.setdefault(s.labels.get("server_address", ""), []).append(s)
            return grouped

        calls, failures = by_dependency("calls"), by_dependency("failures")
        findings = []
        for dependency in sorted(calls):
            n = total(calls[dependency], start, now)
            failed = total(failures.get(dependency, []), start, now)
            evidence = {
                "calls": round(n, 3),
                "failures": round(failed, 3),
                "points": {
                    "calls": _points(calls[dependency], start, now),
                    "failures": _points(failures.get(dependency, []), start, now),
                },
            }
            common = dict(
                threshold=self.threshold,
                window_seconds=self.window_seconds,
                query=query,
                dependency=dependency,
                evidence=evidence,
            )
            if n < self.min_calls:
                findings.append(
                    Finding(
                        self.rule,
                        Status.INSUFFICIENT_DATA,
                        f"{n:.0f} calls to {dependency} in the window, fewer than the {self.min_calls:.0f} needed.",
                        None,
                        **common,
                    )
                )
                continue
            ratio = failed / n
            breached = ratio > self.threshold
            summary = (
                f"{ratio:.1%} of {n:.0f} calls to {dependency} failed "
                f"({'above' if breached else 'within'} the {self.threshold:.1%} threshold)."
            )
            findings.append(Finding(self.rule, Status.BREACH if breached else Status.CLEAR, summary, ratio, **common))
        return findings


Rule = ErrorRate | LatencyP95 | TrafficDrop | MissingHeartbeat | DependencyFailure


def default_rules() -> list[Rule]:
    return [ErrorRate(), LatencyP95(), TrafficDrop(), MissingHeartbeat(), DependencyFailure()]
