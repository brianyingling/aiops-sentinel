"""The alerts table's constraints (migration 0005). There is no alerts API yet, so rows are inserted
directly. `alembic check` can't see check constraints or partial indexes, so these tests are what
pins them."""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.database.models import Alert, AlertRule, AlertSeverity, AlertState
from app.database.session import SessionLocal
from tests.conftest import as_tenant, create_app

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def service(client, tenant: str) -> tuple[str, str, str]:
    """(tenant_id, application_id, service_id) of a fresh service in `tenant`."""
    h = as_tenant(tenant)
    app_id = create_app(client, h, f"app-{uuid.uuid4()}").json()["id"]
    r = client.post(f"/api/v1/applications/{app_id}/services", json={"name": "api"}, headers=h)
    assert r.status_code == 200, r.text
    return h["X-Organization-ID"], app_id, r.json()["id"]


def alert(tenant_id, application_id, service_id, **fields) -> Alert:
    values = dict(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        application_id=application_id,
        service_id=service_id,
        rule=AlertRule.ERROR_RATE,
        severity=AlertSeverity.WARNING,
        summary="10.0% of 100 requests failed with a 5xx status.",
        observed_value=0.1,
        threshold=0.05,
        window_seconds=300,
        query="sum(increase(...))",
        evidence={"requests": 100, "errors": 10},
        started_at=NOW,
        last_evaluated_at=NOW,
    )
    return Alert(**{**values, **fields})


def insert(*alerts: Alert) -> None:
    with SessionLocal() as db:
        db.add_all(alerts)
        db.commit()


def rejected(*alerts: Alert) -> bool:
    with SessionLocal() as db:
        db.add_all(alerts)
        try:
            db.commit()
        except IntegrityError:
            return True
        return False


def test_alert_round_trip(client):
    ids = service(client, "t-alert-model")
    a = alert(*ids, rule=AlertRule.DEPENDENCY_FAILURE, dependency="inventory-api")
    alert_id = a.id  # read before commit expires the instance
    insert(a)
    with SessionLocal() as db:
        stored = db.get(Alert, alert_id)
        assert stored.state is AlertState.FIRING
        assert stored.rule is AlertRule.DEPENDENCY_FAILURE and stored.dependency == "inventory-api"
        assert stored.evidence == {"requests": 100, "errors": 10}
        assert stored.resolved_at is None


def test_only_one_firing_alert_per_service_rule_and_dependency(client):
    ids = service(client, "t-alert-model")
    insert(alert(*ids))
    assert rejected(alert(*ids))
    # Another rule, another dependency, or a resolved alert are all fine.
    insert(
        alert(*ids, rule=AlertRule.LATENCY_P95),
        alert(*ids, rule=AlertRule.DEPENDENCY_FAILURE, dependency="a"),
        alert(*ids, rule=AlertRule.DEPENDENCY_FAILURE, dependency="b"),
        alert(*ids, state=AlertState.RESOLVED, resolved_at=NOW),
        alert(*ids, state=AlertState.RESOLVED, resolved_at=NOW),
    )


def test_resolving_frees_the_slot_for_a_new_alert(client):
    ids = service(client, "t-alert-model")
    first = alert(*ids)
    first_id = first.id
    insert(first)
    with SessionLocal() as db:
        stored = db.get(Alert, first_id)
        stored.state, stored.resolved_at = AlertState.RESOLVED, NOW
        db.commit()
    insert(alert(*ids))


@pytest.mark.parametrize(
    "field", [{"rule": "made_up"}, {"severity": "info"}, {"state": "acknowledged"}], ids=lambda f: next(iter(f))
)
def test_enumerated_columns_are_constrained(client, field):
    ids = service(client, "t-alert-model")
    a = alert(*ids)
    with SessionLocal() as db:
        db.add(a)
        db.flush()
        column = next(iter(field))
        # Bypass the Python enum to reach the database's check constraint.
        with pytest.raises(IntegrityError):
            db.execute(Alert.__table__.update().where(Alert.id == a.id).values({column: field[column]}))


def test_service_must_belong_to_the_alerts_application(client):
    tenant_id, app_id, _ = service(client, "t-alert-model")
    _, _, other_service = service(client, "t-alert-model")
    assert rejected(alert(tenant_id, app_id, other_service))


def test_service_must_belong_to_the_alerts_tenant(client):
    _, victim_app, victim_service = service(client, "t-alert-victim")
    attacker_tenant, _, _ = service(client, "t-alert-attacker")
    assert rejected(alert(attacker_tenant, victim_app, victim_service))
