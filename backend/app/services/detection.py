"""Detection state and alerts for one tenant: what the detection worker reads and writes.

The worker (app/detection/worker.py) fetches telemetry and runs the pure rules; this service
turns their findings into stored state. For each (service, rule, dependency) it advances the
hysteresis (app/detection/hysteresis.py) from the counters in `detection_tracks` and opens,
updates, holds or resolves the alert. Whether a track is firing is read from `alerts`, so the two
never disagree.

Writing needs RECORD_DETECTIONS, which only the worker's SystemContext holds.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database.models import Alert, AlertRule, AlertState, Application, DetectionSetting, DetectionTrack, Service
from ..detection.hysteresis import TrackState, Transition, step
from ..detection.rules import Finding, Status
from ..detection.settings import StoredSetting
from ..tenants.permissions import Permission
from .base import TenantService


@dataclass(frozen=True)
class MonitoredService:
    """A registered service and the identity its telemetry carries."""

    service_id: str
    application_id: str
    name: str  # matches the telemetry's service.name
    environment: str  # matches deployment.environment


@dataclass(frozen=True)
class Outcome:
    rule: AlertRule
    dependency: str
    transition: Transition
    alert_id: str | None


# Rules whose observed value is worse when lower (the traffic rate); for the rest higher is worse.
LOWER_IS_WORSE = frozenset({AlertRule.TRAFFIC_DROP})


def _at_least_as_bad(finding: Finding, alert: Alert) -> bool:
    if finding.rule in LOWER_IS_WORSE:
        return finding.observed_value <= alert.observed_value
    return finding.observed_value >= alert.observed_value


def tenants_with_services(db: Session) -> list[str]:
    """Every organization that has registered a service.

    The one deliberately cross-tenant read in detection: it returns only ids, and the worker then
    builds a SystemContext per tenant, so all further access is scoped to that tenant.
    """
    return list(db.scalars(select(Service.tenant_id).distinct().order_by(Service.tenant_id)))


def as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes even for timezone-aware columns; everything here is UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class DetectionService(TenantService):
    def monitored_services(self) -> list[MonitoredService]:
        self._require(Permission.READ)
        rows = self.db.execute(
            select(Service.id, Service.application_id, Service.name, Application.environment)
            .join(
                Application,
                (Application.tenant_id == Service.tenant_id) & (Application.id == Service.application_id),
            )
            .where(Service.tenant_id == self.tenant_id)
            .order_by(Service.name, Service.id)
        )
        return [MonitoredService(sid, aid, name, str(env)) for sid, aid, name, env in rows]

    def rule_settings(self) -> dict[str, dict[AlertRule, StoredSetting]]:
        """Every service's stored detection settings, by service id, in one query."""
        self._require(Permission.READ)
        settings: dict[str, dict[AlertRule, StoredSetting]] = {}
        for row in self.db.scalars(select(DetectionSetting).where(DetectionSetting.tenant_id == self.tenant_id)):
            settings.setdefault(row.service_id, {})[row.rule] = StoredSetting(row.enabled, dict(row.params or {}))
        return settings

    def disable(self, service: MonitoredService, rule: AlertRule, now: datetime) -> list[Outcome]:
        """The rule is turned off for this service: resolve its firing alerts and reset its
        counters, and commit. Nothing would evaluate those alerts again, so left alone they would
        stay open forever. `last_seen_at` is kept for when the rule comes back.
        """
        self._require(Permission.RECORD_DETECTIONS)
        outcomes = []
        for alert in self.db.scalars(
            select(Alert).where(
                Alert.tenant_id == self.tenant_id,
                Alert.service_id == service.service_id,
                Alert.rule == rule,
                Alert.state == AlertState.FIRING,
            )
        ):
            alert.state, alert.resolved_at, alert.last_evaluated_at = AlertState.RESOLVED, now, now
            alert.data_missing_since = None
            alert.summary = f"{alert.summary} Resolved because the rule was disabled for this service."
            outcomes.append(Outcome(rule, alert.dependency, Transition.RESOLVE, alert.id))
        for track in self.db.scalars(
            select(DetectionTrack).where(
                DetectionTrack.tenant_id == self.tenant_id,
                DetectionTrack.service_id == service.service_id,
                DetectionTrack.rule == rule,
            )
        ):
            track.breaches = track.clears = 0
        self.db.commit()
        return outcomes

    def last_seen_at(self, service_id: str) -> float | None:
        """When the service last reported telemetry, as remembered from earlier cycles."""
        self._require(Permission.RECORD_DETECTIONS)
        seen = self.db.scalar(
            select(DetectionTrack.last_seen_at).where(
                DetectionTrack.tenant_id == self.tenant_id,
                DetectionTrack.service_id == service_id,
                DetectionTrack.rule == AlertRule.MISSING_HEARTBEAT,
                DetectionTrack.dependency == "",
            )
        )
        return as_utc(seen).timestamp() if seen else None

    def record(
        self, service: MonitoredService, rule: AlertRule, findings: Sequence[Finding], now: datetime
    ) -> list[Outcome]:
        """Apply one rule's findings for one service at evaluation time `now`, and commit.

        Besides the findings, it advances every firing alert and every track with pending breaches
        for this rule. A dependency that no longer appears in the findings (no calls to it at all)
        is treated as INSUFFICIENT_DATA: a firing alert on it is held, not resolved.

        Idempotent per evaluation time: a track that has already advanced at `now` (or later) is
        left alone, so evaluating the same minute twice counts it once.
        """
        self._require(Permission.RECORD_DETECTIONS)
        scope = (
            DetectionTrack.tenant_id == self.tenant_id,
            DetectionTrack.service_id == service.service_id,
            DetectionTrack.rule == rule,
        )
        tracks = {t.dependency: t for t in self.db.scalars(select(DetectionTrack).where(*scope))}
        firing = {
            a.dependency: a
            for a in self.db.scalars(
                select(Alert).where(
                    Alert.tenant_id == self.tenant_id,
                    Alert.service_id == service.service_id,
                    Alert.rule == rule,
                    Alert.state == AlertState.FIRING,
                )
            )
        }
        by_dependency = {f.dependency: f for f in findings}
        pending = {d for d, t in tracks.items() if t.breaches}
        outcomes = []
        for dependency in sorted(set(by_dependency) | set(firing) | pending):
            finding = by_dependency.get(dependency)
            breached = None if finding is None or finding.status is Status.INSUFFICIENT_DATA else finding.breached
            track = tracks.get(dependency)
            if track is not None and as_utc(track.evaluated_at) >= now:
                continue  # this minute was already judged
            if track is None:
                track = DetectionTrack(
                    tenant_id=self.tenant_id,
                    application_id=service.application_id,
                    service_id=service.service_id,
                    rule=rule,
                    dependency=dependency,
                    breaches=0,
                    clears=0,
                )
                self.db.add(track)
            alert = firing.get(dependency)
            state, transition = step(TrackState(alert is not None, track.breaches, track.clears), breached)
            track.breaches, track.clears, track.evaluated_at = state.breaches, state.clears, now
            if finding is not None and rule is AlertRule.MISSING_HEARTBEAT:
                seen = finding.evidence.get("last_seen_at")
                if seen is not None:
                    track.last_seen_at = datetime.fromtimestamp(seen, timezone.utc)
            alert = self._apply(service, transition, finding, alert, now)
            outcomes.append(Outcome(rule, dependency, transition, alert.id if alert else None))
        self.db.commit()
        return outcomes

    def _apply(
        self,
        service: MonitoredService,
        transition: Transition,
        finding: Finding | None,
        alert: Alert | None,
        now: datetime,
    ) -> Alert | None:
        if transition is Transition.FIRE:
            assert finding is not None and finding.breached  # FIRE only follows a breach
            alert = Alert(
                tenant_id=self.tenant_id,
                application_id=service.application_id,
                service_id=service.service_id,
                rule=finding.rule,
                dependency=finding.dependency,
                state=AlertState.FIRING,
                started_at=now,
                **self._observation(finding),
                last_evaluated_at=now,
            )
            self.db.add(alert)
            self.db.flush()  # assigns the id
            return alert
        if alert is None:
            return None
        alert.last_evaluated_at = now
        if transition is Transition.HOLD:
            alert.data_missing_since = alert.data_missing_since or now
        elif transition is Transition.UPDATE:
            alert.data_missing_since = None
            # The alert shows its worst observation: a breach at least as bad replaces it, and
            # anything milder (including clears while recovering) leaves it. So a resolved alert
            # still says how bad it got, and its severity never drops while it fires. Seen live:
            # refreshing on every breach left a 30% error spike showing 7% and "warning".
            if finding is not None and finding.breached and _at_least_as_bad(finding, alert):
                for key, value in self._observation(finding).items():
                    setattr(alert, key, value)
        elif transition is Transition.RESOLVE:
            alert.state = AlertState.RESOLVED
            alert.resolved_at = now
            alert.data_missing_since = None
        return alert

    @staticmethod
    def _observation(finding: Finding) -> dict:
        return dict(
            severity=finding.severity,
            summary=finding.summary,
            observed_value=finding.observed_value,
            threshold=finding.threshold,
            window_seconds=finding.window_seconds,
            query=finding.query,
            evidence=finding.evidence,
        )
