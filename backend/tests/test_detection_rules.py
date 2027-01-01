"""The detection rules on synthetic per-minute series (no Prometheus, no database)."""

import math

import pytest

from app.database.models import AlertRule, AlertSeverity
from app.detection.rules import (
    DependencyFailure,
    ErrorRate,
    LatencyP95,
    MissingHeartbeat,
    Status,
    TrafficDrop,
    default_rules,
    selector,
)
from app.detection.series import Series, from_prometheus_matrix, histogram_quantile, median

NOW = 1_800_000_000.0
SEL = selector("checkout-api", "development")


def minutes(values, *, end=NOW, labels=None):
    """One series with a point per minute, the last at `end`."""
    n = len(values)
    return Series(labels or {}, tuple((end - 60 * (n - 1 - i), float(v)) for i, v in enumerate(values)))


def only(findings):
    (finding,) = findings
    return finding


# --- selector and series helpers ---


def test_selector_escapes_label_values():
    assert selector('we"ird\\name', "development") == (
        'service_name="we\\"ird\\\\name", deployment_environment="development"'
    )


def test_from_prometheus_matrix_drops_nan_and_parses_values():
    (series,) = from_prometheus_matrix(
        [{"metric": {"le": "0.1"}, "values": [[1, "2"], [2, "NaN"], [3, "+Inf"], [4, "3.5"]]}]
    )
    assert series.labels == {"le": "0.1"}
    assert series.points == ((1.0, 2.0), (4.0, 3.5))


def test_median():
    assert median([3, 1, 2]) == 2
    assert median([4, 1, 2, 3]) == 2.5


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        (0.5, 0.1 + (0.2 - 0.1) * (50 - 40) / (90 - 40)),  # inside the second bucket
        (0.2, 0.1 * 20 / 40),  # first bucket interpolates from 0
        (0.99, 0.5),  # rank in +Inf -> highest finite bound
    ],
)
def test_histogram_quantile_matches_prometheus(q, expected):
    buckets = {0.1: 40, 0.2: 90, 0.5: 95, math.inf: 100}
    assert histogram_quantile(q, buckets) == pytest.approx(expected)


def test_histogram_quantile_without_data():
    assert histogram_quantile(0.95, {}) is None
    assert histogram_quantile(0.95, {0.1: 0, math.inf: 0}) is None
    assert histogram_quantile(0.95, {0.1: 5}) is None  # no +Inf bucket


def test_histogram_quantile_repairs_non_monotonic_counts():
    # increase() extrapolation can leave a higher bucket slightly below a lower one. Treated as
    # equal to the bucket before it, so quantiles stay in range and never decrease with q.
    buckets = {0.1: 40.0, 0.2: 60.0, 0.5: 59.5, math.inf: 100.0}
    values = [histogram_quantile(q / 100, buckets) for q in range(1, 100)]
    assert all(0 <= v <= 0.5 for v in values)
    assert values == sorted(values)


# --- error_rate ---


def error_data(requests, errors):
    return {"requests": [minutes(requests)], "errors": [minutes(errors)] if errors is not None else []}


def test_error_rate_breaches_above_threshold():
    f = only(ErrorRate().evaluate(error_data([20] * 5, [2] * 5), NOW, SEL))
    assert f.status is Status.BREACH and f.breached
    assert f.observed_value == pytest.approx(0.10)
    assert f.threshold == 0.05 and f.window_seconds == 300
    assert f.severity is AlertSeverity.WARNING
    assert "10.0% of 100 requests" in f.summary
    assert 'http_response_status_code=~"5.."' in f.query and SEL in f.query
    assert f.evidence["requests"] == 100 and f.evidence["errors"] == 10
    assert len(f.evidence["points"]["requests"]) == 5


def test_error_rate_clear_and_no_error_series():
    f = only(ErrorRate().evaluate(error_data([20] * 5, None), NOW, SEL))
    assert f.status is Status.CLEAR and f.observed_value == 0


def test_error_rate_critical_above_four_times_threshold():
    f = only(ErrorRate().evaluate(error_data([10] * 5, [3] * 5), NOW, SEL))
    assert f.breached and f.severity is AlertSeverity.CRITICAL
    assert "Critical" in f.summary


def test_error_rate_needs_minimum_volume():
    f = only(ErrorRate().evaluate(error_data([3] * 5, [3] * 5), NOW, SEL))
    assert f.status is Status.INSUFFICIENT_DATA and not f.breached
    assert f.observed_value is None


def test_error_rate_ignores_points_outside_the_window():
    # An old burst of errors, 10 minutes ago, followed by clean traffic.
    data = {"requests": [minutes([50] + [0] * 5 + [20] * 5)], "errors": [minutes([50] + [0] * 10)]}
    f = only(ErrorRate().evaluate(data, NOW, SEL))
    assert f.status is Status.CLEAR and f.evidence["errors"] == 0


def test_error_rate_with_gaps_uses_the_points_present():
    series = Series({}, ((NOW - 240, 30.0), (NOW, 30.0)))  # three missing minutes
    f = only(ErrorRate().evaluate({"requests": [series], "errors": []}, NOW, SEL))
    assert f.status is Status.CLEAR and f.evidence["requests"] == 60


# --- latency_p95 ---


def bucket_data(per_minute: dict[str, float]):
    return {"buckets": [minutes([count] * 5, labels={"le": le}) for le, count in per_minute.items()]}


def test_latency_p95_breaches():
    # 100 requests a minute: 10 under 100 ms, the rest between 0.5 s and 1 s.
    data = bucket_data({"0.1": 10, "0.5": 10, "1": 100, "+Inf": 100})
    f = only(LatencyP95().evaluate(data, NOW, SEL))
    assert f.breached
    assert f.observed_value == pytest.approx(0.5 + 0.5 * (475 - 50) / 450)
    assert f.evidence["requests"] == 500 and f.evidence["buckets"]["+Inf"] == 500
    assert "ms" in f.summary and "le" in f.query


def test_latency_p95_clear():
    f = only(LatencyP95().evaluate(bucket_data({"0.1": 100, "0.5": 100, "+Inf": 100}), NOW, SEL))
    assert f.status is Status.CLEAR and f.observed_value <= 0.1


def test_latency_p95_needs_minimum_volume():
    f = only(LatencyP95().evaluate(bucket_data({"1": 1, "+Inf": 1}), NOW, SEL))
    assert f.status is Status.INSUFFICIENT_DATA


def test_latency_p95_without_data():
    f = only(LatencyP95().evaluate({}, NOW, SEL))
    assert f.status is Status.INSUFFICIENT_DATA


# --- traffic_drop ---


def traffic(baseline_per_min, recent_per_min, *, baseline_minutes=60, recent_minutes=10):
    return {"requests": [minutes([baseline_per_min] * baseline_minutes + [recent_per_min] * recent_minutes)]}


def test_traffic_drop_breaches():
    f = only(TrafficDrop().evaluate(traffic(300, 60), NOW, SEL))  # 5 req/s -> 1 req/s
    assert f.breached
    assert f.observed_value == pytest.approx(1.0)
    assert f.threshold == pytest.approx(2.5)
    assert f.evidence["baseline_median_rps"] == 5 and f.evidence["baseline_minutes"] == 60


def test_traffic_drop_clear_when_steady():
    assert only(TrafficDrop().evaluate(traffic(300, 290), NOW, SEL)).status is Status.CLEAR


def test_traffic_drop_counts_missing_recent_minutes_as_zero():
    # The service stopped reporting: baseline minutes end 10 minutes ago, nothing since.
    data = {"requests": [minutes([300] * 60, end=NOW - 600)]}
    f = only(TrafficDrop().evaluate(data, NOW, SEL))
    assert f.breached and f.observed_value == 0


def test_traffic_drop_needs_baseline_history():
    f = only(TrafficDrop().evaluate(traffic(300, 0, baseline_minutes=20), NOW, SEL))
    assert f.status is Status.INSUFFICIENT_DATA and "baseline history" in f.summary


def test_traffic_drop_ignores_low_baselines():
    f = only(TrafficDrop().evaluate(traffic(3, 0), NOW, SEL))  # 0.05 req/s
    assert f.status is Status.INSUFFICIENT_DATA


def test_traffic_drop_baseline_is_robust_to_a_spike():
    data = {"requests": [minutes([300] * 55 + [100_000] * 5 + [280] * 10)]}
    assert only(TrafficDrop().evaluate(data, NOW, SEL)).status is Status.CLEAR


# --- missing_heartbeat ---


def heartbeat(last_sample_time):
    return {"last_sample": [minutes([last_sample_time] * 3)]}


def test_heartbeat_clear_when_recent():
    f = only(MissingHeartbeat().evaluate(heartbeat(NOW - 20), NOW, SEL))
    assert f.status is Status.CLEAR and f.observed_value == 20
    assert f.severity is AlertSeverity.CRITICAL
    assert f.evidence["last_seen_at"] == NOW - 20


def test_heartbeat_breaches_after_timeout():
    f = only(MissingHeartbeat().evaluate(heartbeat(NOW - 200), NOW, SEL))
    assert f.breached and f.observed_value == 200


def test_heartbeat_uses_last_seen_once_the_series_is_gone():
    f = only(MissingHeartbeat().evaluate({}, NOW, SEL, last_seen_at=NOW - 900))
    assert f.breached and f.observed_value == 900


def test_heartbeat_never_seen_is_not_an_alert():
    f = only(MissingHeartbeat().evaluate({}, NOW, SEL))
    assert f.status is Status.INSUFFICIENT_DATA and "never reported" in f.summary


def test_heartbeat_prefers_the_newest_evidence():
    f = only(MissingHeartbeat().evaluate(heartbeat(NOW - 10), NOW, SEL, last_seen_at=NOW - 900))
    assert f.status is Status.CLEAR and f.observed_value == 10


# --- dependency_failure ---


def dep(name, values):
    return minutes(values, labels={"server_address": name})


def test_dependency_failure_one_finding_per_dependency():
    data = {
        "calls": [dep("inventory-api", [20] * 5), dep("payments-api", [20] * 5)],
        "failures": [dep("inventory-api", [5] * 5)],
    }
    by_dep = {f.dependency: f for f in DependencyFailure().evaluate(data, NOW, SEL)}
    assert set(by_dep) == {"inventory-api", "payments-api"}
    assert by_dep["inventory-api"].breached and by_dep["inventory-api"].observed_value == pytest.approx(0.25)
    assert "inventory-api" in by_dep["inventory-api"].summary
    assert by_dep["payments-api"].status is Status.CLEAR
    assert 'error_type!=""' in by_dep["inventory-api"].query


def test_dependency_failure_needs_minimum_calls():
    data = {"calls": [dep("inventory-api", [1] * 5)], "failures": [dep("inventory-api", [1] * 5)]}
    assert only(DependencyFailure().evaluate(data, NOW, SEL)).status is Status.INSUFFICIENT_DATA


def test_dependency_failure_without_calls_has_no_findings():
    assert DependencyFailure().evaluate({}, NOW, SEL) == []


# --- all rules ---


def test_every_rule_is_covered_once():
    assert sorted(r.rule for r in default_rules()) == sorted(AlertRule)


@pytest.mark.parametrize("rule", default_rules(), ids=lambda r: r.rule.value)
def test_queries_are_scoped_to_the_service(rule):
    for spec in rule.queries(SEL).values():
        assert SEL in spec.promql
        assert spec.range_seconds > 0 and spec.step_seconds == 60


@pytest.mark.parametrize("rule", default_rules(), ids=lambda r: r.rule.value)
def test_no_data_never_breaches(rule):
    assert not any(f.breached for f in rule.evaluate({}, NOW, SEL))


def test_traffic_drop_without_baseline_is_clear_once_traffic_flows():
    # Traffic is back after a long outage: the previous hour is empty, the last 10 minutes aren't.
    # Without this, a firing traffic_drop alert would be held until the baseline refilled.
    for data in (traffic(300, 300, baseline_minutes=5), traffic(0, 300)):
        f = only(TrafficDrop().evaluate(data, NOW, SEL))
        assert f.status is Status.CLEAR and "no drop" in f.summary
