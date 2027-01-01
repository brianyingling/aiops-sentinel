"""Links from an alert to the telemetry behind it (Step 5, part 3).

Pure: the caller passes the base URLs and the current time, so the links are the same in tests
and live. The URLs are the ones a person's browser uses (GRAFANA_PUBLIC_URL,
PROMETHEUS_PUBLIC_URL), not the in-cluster addresses the worker queries.

Every link covers the same range: from 15 minutes before the alert started (so the lead-up is
visible) to when it resolved, or now while it is still firing.
"""

import json
import math
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from ..database.models import AlertRule

DASHBOARD_UID = "sentinel-service-overview"  # infrastructure/observability/grafana/dashboards/
PROMETHEUS_DS = {"type": "prometheus", "uid": "prometheus"}
TEMPO_DS = {"type": "tempo", "uid": "tempo"}
LEAD_UP = timedelta(minutes=15)

# Rules whose breach shows up in individual requests, so a trace search can show examples.
TRACED_RULES = {AlertRule.ERROR_RATE, AlertRule.LATENCY_P95, AlertRule.DEPENDENCY_FAILURE}


def _utc(value: datetime) -> datetime:
    # SQLite hands back naive datetimes; they were stored as UTC.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _ms(value: datetime) -> str:
    return str(int(value.timestamp() * 1000))


def _quote(value: str) -> str:
    """A TraceQL string literal."""
    return json.dumps(value)


def time_range(started_at: datetime, resolved_at: datetime | None, now: datetime) -> tuple[datetime, datetime]:
    start = _utc(started_at) - LEAD_UP
    end = _utc(resolved_at) if resolved_at else _utc(now)
    return start, max(end, start + LEAD_UP)


def _explore(grafana_url: str, datasource: dict, query: dict, start: datetime, end: datetime) -> str:
    panes = {
        "alert": {
            "datasource": datasource["uid"],
            "queries": [{"refId": "A", "datasource": datasource, **query}],
            "range": {"from": _ms(start), "to": _ms(end)},
        }
    }
    params = {"schemaVersion": "1", "orgId": "1", "panes": json.dumps(panes, separators=(",", ":"))}
    return f"{grafana_url}/explore?{urlencode(params)}"


def trace_query(rule: AlertRule, service_name: str, environment: str, dependency: str, threshold: float) -> str | None:
    """TraceQL for example requests behind the alert, or None for rules with nothing to trace."""
    if rule not in TRACED_RULES:
        return None
    scope = f"resource.service.name = {_quote(service_name)} && resource.deployment.environment = {_quote(environment)}"
    if rule is AlertRule.ERROR_RATE:
        return f"{{ {scope} && kind = server && status = error }}"
    if rule is AlertRule.LATENCY_P95:
        return f"{{ {scope} && kind = server && duration > {round(threshold * 1000)}ms }}"
    # dependency_failure: this service's failed calls to that dependency.
    return f"{{ {scope} && kind = client && span.server.address = {_quote(dependency)} && status = error }}"


def telemetry_links(
    *,
    rule: AlertRule,
    service_name: str,
    environment: str,
    dependency: str,
    threshold: float,
    query: str,
    started_at: datetime,
    resolved_at: datetime | None,
    now: datetime,
    grafana_url: str,
    prometheus_url: str,
) -> dict[str, str | None]:
    grafana_url, prometheus_url = grafana_url.rstrip("/"), prometheus_url.rstrip("/")
    start, end = time_range(started_at, resolved_at, now)

    dashboard = f"{grafana_url}/d/{DASHBOARD_UID}?" + urlencode(
        {"var-env": environment, "var-service": service_name, "from": _ms(start), "to": _ms(end)}
    )
    explore = _explore(grafana_url, PROMETHEUS_DS, {"expr": query, "range": True}, start, end)
    prometheus = f"{prometheus_url}/graph?" + urlencode(
        {
            "g0.expr": query,
            "g0.tab": "0",
            "g0.range_input": f"{math.ceil((end - start).total_seconds() / 60)}m",
            "g0.end_input": end.strftime("%Y-%m-%d %H:%M:%S"),
        }
    )
    traceql = trace_query(rule, service_name, environment, dependency, threshold)
    traces = (
        _explore(grafana_url, TEMPO_DS, {"queryType": "traceql", "query": traceql, "limit": 20}, start, end)
        if traceql
        else None
    )
    return {"dashboard": dashboard, "explore": explore, "prometheus": prometheus, "traces": traces}
