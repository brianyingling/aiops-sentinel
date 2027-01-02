"""Per-service detection settings (Step 5, part 3b): validation, the API, and the worker using them."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.database.models import AlertRule, AlertState, DetectionSetting, DetectionTrack
from app.database.session import SessionLocal
from app.detection.rules import ErrorRate, TrafficDrop, default_rules
from app.detection.settings import (
    SETTINGS,
    ErrorRateSettings,
    MissingHeartbeatSettings,
    StoredSetting,
    TrafficDropSettings,
    rules_for,
)
from tests.conftest import as_tenant, create_app
from tests.test_detection_worker import NOW, Clock, FakeSource, alerts, errors_after, setup_service, transitions


def _path(app_id: str, service_id: str) -> str:
    return f"/api/v1/applications/{app_id}/services/{service_id}/detection"


# --- validation (pure) -----------------------------------------------------------------------


def test_every_rule_has_a_settings_model():
    assert set(SETTINGS) == set(AlertRule)
    assert {model.rule_cls for model in SETTINGS.values()} == {type(rule) for rule in default_rules()}


def test_defaults_come_from_the_rules():
    assert ErrorRateSettings.defaults() == {
        "threshold": 0.05,
        "min_requests": 20,
        "window_seconds": 300,
        "critical_multiplier": 4,
    }


def test_overrides_are_only_what_was_set():
    assert ErrorRateSettings(threshold=0.1).overrides() == {"threshold": 0.1}
    assert ErrorRateSettings(threshold=0.1).effective() == ErrorRate(threshold=0.1)


@pytest.mark.parametrize(
    "model,values",
    [
        (ErrorRateSettings, {"threshold": 0}),
        (ErrorRateSettings, {"threshold": 1}),
        (ErrorRateSettings, {"window_seconds": 90}),  # not whole minutes
        (ErrorRateSettings, {"window_seconds": 7200}),
        (ErrorRateSettings, {"min_requests": 0}),
        (ErrorRateSettings, {"quantile": 0.5}),  # not a setting of this rule
        (TrafficDropSettings, {"recent_seconds": 3600}),  # not shorter than the default baseline
        (TrafficDropSettings, {"baseline_seconds": 600, "recent_seconds": 600}),
        (MissingHeartbeatSettings, {"timeout_seconds": 900}),  # not shorter than the default lookback
    ],
)
def test_invalid_settings_are_rejected(model, values):
    with pytest.raises(ValueError):
        model(**values)


def test_combinations_are_checked_on_effective_values():
    assert TrafficDropSettings(recent_seconds=3600, baseline_seconds=7200).effective().recent_seconds == 3600
    assert MissingHeartbeatSettings(timeout_seconds=900, lookback_seconds=1800).overrides() == {
        "timeout_seconds": 900,
        "lookback_seconds": 1800,
    }


def test_rules_for_applies_overrides_and_skips_disabled_rules():
    chosen = rules_for(
        default_rules(),
        {
            AlertRule.ERROR_RATE: StoredSetting(True, {"threshold": 0.2}),
            AlertRule.TRAFFIC_DROP: StoredSetting(False, {}),
        },
    )
    assert ErrorRate(threshold=0.2) in chosen.active
    assert all(not isinstance(rule, TrafficDrop) for rule in chosen.active)
    assert chosen.disabled == [AlertRule.TRAFFIC_DROP]
    assert len(chosen.active) == 4 and chosen.errors == []


def test_rules_for_falls_back_to_defaults_for_invalid_stored_settings():
    chosen = rules_for(default_rules(), {AlertRule.ERROR_RATE: StoredSetting(True, {"threshold": 5})})
    assert ErrorRate() in chosen.active
    assert len(chosen.errors) == 1 and "error_rate" in chosen.errors[0]


def test_rules_for_applies_to_the_given_base_rules():
    chosen = rules_for([ErrorRate(min_requests=1)], {AlertRule.ERROR_RATE: StoredSetting(True, {"threshold": 0.2})})
    assert chosen.active == [ErrorRate(min_requests=1, threshold=0.2)]


# --- API -------------------------------------------------------------------------------------


@pytest.fixture
def svc(client):
    tenant = f"settings-{uuid.uuid4()}"
    tenant_id, app_id, service_id = setup_service(client, tenant)
    return {"headers": as_tenant(tenant), "tenant_id": tenant_id, "app_id": app_id, "service_id": service_id}


def test_defaults_before_any_change(client, svc):
    r = client.get(_path(svc["app_id"], svc["service_id"]), headers=svc["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["service_id"] == svc["service_id"]
    assert body["updated_at"] is None and body["updated_by"] is None
    assert set(body["rules"]) == {rule.value for rule in AlertRule}
    for rule, settings in body["rules"].items():
        assert settings["enabled"] is True
        assert settings["overrides"] == {}
        assert settings["effective"] == settings["defaults"] == SETTINGS[AlertRule(rule)].defaults()


def test_put_sets_overrides_and_records_who(client, svc):
    body = {"latency_p95": {"threshold_seconds": 1.5}, "traffic_drop": {"enabled": False}}
    r = client.put(_path(svc["app_id"], svc["service_id"]), json=body, headers=svc["headers"])
    assert r.status_code == 200, r.text
    rules = r.json()["rules"]
    assert rules["latency_p95"]["overrides"] == {"threshold_seconds": 1.5}
    assert rules["latency_p95"]["effective"]["threshold_seconds"] == 1.5
    assert rules["latency_p95"]["effective"]["window_seconds"] == 300  # default kept
    assert rules["traffic_drop"]["enabled"] is False
    assert rules["error_rate"] == {**rules["error_rate"], "enabled": True, "overrides": {}}

    members = client.get("/api/v1/members", headers=svc["headers"]).json()["items"]
    (owner,) = [m for m in members if m["user"] == svc["headers"]["X-User-ID"]]
    assert r.json()["updated_by"] == owner["user_id"]
    assert r.json()["updated_at"] is not None
    assert client.get(_path(svc["app_id"], svc["service_id"]), headers=svc["headers"]).json() == r.json()


def test_put_replaces_everything(client, svc):
    path = _path(svc["app_id"], svc["service_id"])
    client.put(path, json={"error_rate": {"threshold": 0.2, "min_requests": 50}}, headers=svc["headers"])
    rules = client.put(path, json={"error_rate": {"threshold": 0.3}}, headers=svc["headers"]).json()["rules"]
    assert rules["error_rate"]["overrides"] == {"threshold": 0.3}  # min_requests went back to its default

    reset = client.put(path, json={}, headers=svc["headers"]).json()
    assert all(s["overrides"] == {} and s["enabled"] for s in reset["rules"].values())
    assert reset["updated_at"] is not None  # who reset it is still recorded


@pytest.mark.parametrize(
    "body",
    [
        {"cpu": {}},
        {"error_rate": {"threshold": 1.5}},
        {"error_rate": {"quantile": 0.5}},
        {"latency_p95": {"window_seconds": 90}},
        {"traffic_drop": {"recent_seconds": 3600}},
        {"missing_heartbeat": {"timeout_seconds": 900}},
        {"error_rate": {"enabled": "sometimes"}},
    ],
)
def test_invalid_put_is_422_and_changes_nothing(client, svc, body):
    path = _path(svc["app_id"], svc["service_id"])
    before = client.get(path, headers=svc["headers"]).json()
    r = client.put(path, json=body, headers=svc["headers"])
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "validation_error"
    assert client.get(path, headers=svc["headers"]).json() == before


def test_service_must_belong_to_the_application(client, svc):
    h = svc["headers"]
    other_app = create_app(client, h, f"other-{uuid.uuid4()}").json()["id"]
    other_service = client.post(f"/api/v1/applications/{other_app}/services", json={"name": "x"}, headers=h).json()[
        "id"
    ]
    for path in [
        _path(svc["app_id"], str(uuid.uuid4())),
        _path(str(uuid.uuid4()), svc["service_id"]),
        _path(svc["app_id"], other_service),  # a real service, but of another application
    ]:
        r = client.get(path, headers=svc["headers"])
        assert r.status_code == 404, r.text
        assert r.json()["error"]["message"] == "Service not found"


def test_viewer_can_read_but_not_change(client, svc):
    viewer = f"viewer-{uuid.uuid4()}"
    client.post("/api/v1/members", json={"user": viewer, "role": "viewer"}, headers=svc["headers"])
    headers = {"X-User-ID": viewer, "X-Organization-ID": svc["tenant_id"]}
    path = _path(svc["app_id"], svc["service_id"])
    assert client.get(path, headers=headers).status_code == 200
    assert client.put(path, json={}, headers=headers).status_code == 403


def test_rule_check_constraint(client, svc):
    client.put(_path(svc["app_id"], svc["service_id"]), json={}, headers=svc["headers"])
    with SessionLocal() as db:
        row_id = db.scalar(select(DetectionSetting.id).where(DetectionSetting.service_id == svc["service_id"]))
        with pytest.raises(IntegrityError):
            db.execute(text("UPDATE detection_settings SET rule = 'made_up' WHERE id = :id"), {"id": row_id})
            db.commit()


# --- the worker uses them -----------------------------------------------------------------------


def test_a_lower_threshold_fires_where_the_default_would_not(client, svc):
    clock = Clock(FakeSource({"checkout-api": errors_after(NOW, share=0.03)}), svc["tenant_id"])
    clock.cycles(4)
    assert alerts(svc["tenant_id"], AlertRule.ERROR_RATE) == []  # 3% is within the default 5%

    r = client.put(
        _path(svc["app_id"], svc["service_id"]), json={"error_rate": {"threshold": 0.02}}, headers=svc["headers"]
    )
    assert r.status_code == 200
    reports = clock.cycles(2)
    assert ("error_rate", "fire") in transitions(reports[1])
    (alert,) = alerts(svc["tenant_id"], AlertRule.ERROR_RATE)
    assert alert.threshold == 0.02 and "2.0%" in alert.summary


def test_disabling_a_rule_resolves_its_alert_and_stops_evaluating_it(client, svc):
    source = FakeSource({"checkout-api": errors_after(NOW)})
    clock = Clock(source, svc["tenant_id"])
    clock.cycles(3)
    (alert,) = alerts(svc["tenant_id"], AlertRule.ERROR_RATE)
    assert alert.state is AlertState.FIRING

    client.put(_path(svc["app_id"], svc["service_id"]), json={"error_rate": {"enabled": False}}, headers=svc["headers"])
    source.queries.clear()
    report = clock.cycle()
    assert ("error_rate", "resolve") in transitions(report)
    (alert,) = alerts(svc["tenant_id"], AlertRule.ERROR_RATE)
    assert alert.state is AlertState.RESOLVED and "disabled" in alert.summary
    assert not any('"5.."' in q for q in source.queries)  # the rule no longer queries
    with SessionLocal() as db:
        (track,) = db.scalars(
            select(DetectionTrack).where(
                DetectionTrack.service_id == svc["service_id"], DetectionTrack.rule == AlertRule.ERROR_RATE
            )
        )
        assert (track.breaches, track.clears) == (0, 0)

    assert transitions(clock.cycle()) == []  # nothing left to resolve

    # Re-enabled: it starts counting from zero and fires after two breaches again.
    client.put(_path(svc["app_id"], svc["service_id"]), json={}, headers=svc["headers"])
    first, second = clock.cycles(2)
    assert ("error_rate", "fire") not in transitions(first)
    assert ("error_rate", "fire") in transitions(second)
    assert len(alerts(svc["tenant_id"], AlertRule.ERROR_RATE)) == 2


def test_invalid_stored_settings_use_defaults_and_report_it(client, svc):
    client.put(_path(svc["app_id"], svc["service_id"]), json={}, headers=svc["headers"])
    with SessionLocal() as db:  # e.g. a later release tightened a bound
        db.execute(
            text("UPDATE detection_settings SET params = :p WHERE service_id = :s AND rule = 'error_rate'"),
            {"p": '{"threshold": 5}', "s": svc["service_id"]},
        )
        db.commit()
    clock = Clock(FakeSource({"checkout-api": errors_after(NOW)}), svc["tenant_id"])
    reports = clock.cycles(3)
    assert all(any("error_rate: stored settings are invalid" in e for e in r.errors) for r in reports)
    assert ("error_rate", "fire") in transitions(reports[2])  # still detected, with the defaults
    (alert,) = alerts(svc["tenant_id"], AlertRule.ERROR_RATE)
    assert alert.threshold == 0.05


def test_settings_apply_only_to_their_service(client, svc):
    h = svc["headers"]
    r = client.post(f"/api/v1/applications/{svc['app_id']}/services", json={"name": "inventory-api"}, headers=h)
    assert r.status_code == 200
    client.put(_path(svc["app_id"], svc["service_id"]), json={"error_rate": {"enabled": False}}, headers=h)
    failing = errors_after(NOW)
    clock = Clock(FakeSource({"checkout-api": failing, "inventory-api": failing}), svc["tenant_id"])
    clock.cycles(3)
    (alert,) = alerts(svc["tenant_id"], AlertRule.ERROR_RATE)
    assert alert.service_id == r.json()["id"]
