from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import Select, select

from ..config import settings
from ..database.models import Alert, AlertRule, AlertState, Application, Service
from ..detection.links import telemetry_links
from ..tenants.permissions import Permission
from .base import TenantService
from .errors import NotFoundError


@dataclass(frozen=True)
class AlertView:
    """An alert with the service it belongs to and links to the telemetry behind it."""

    alert: Alert
    service_name: str
    environment: str
    links: dict[str, str | None]


class AlertService(TenantService):
    """Reads alerts. Only the detection worker writes them (services/detection.py)."""

    def _select(self) -> Select:
        return (
            select(Alert, Service.name, Application.environment)
            .join(Service, (Service.tenant_id == Alert.tenant_id) & (Service.id == Alert.service_id))
            .join(Application, (Application.tenant_id == Alert.tenant_id) & (Application.id == Alert.application_id))
            .where(Alert.tenant_id == self.tenant_id)
        )

    def _view(self, alert: Alert, service_name: str, environment: str, now: datetime) -> AlertView:
        links = telemetry_links(
            rule=alert.rule,
            service_name=service_name,
            environment=environment,
            dependency=alert.dependency,
            threshold=alert.threshold,
            query=alert.query,
            started_at=alert.started_at,
            resolved_at=alert.resolved_at,
            now=now,
            grafana_url=settings.grafana_public_url,
            prometheus_url=settings.prometheus_public_url,
        )
        return AlertView(alert, service_name, str(environment), links)

    def list(
        self,
        limit: int,
        offset: int,
        *,
        state: AlertState | None = None,
        application_id: str | None = None,
        service_id: str | None = None,
        rule: AlertRule | None = None,
    ) -> tuple[list[AlertView], int]:
        self._require(Permission.READ)
        stmt = self._select()
        if state is not None:
            stmt = stmt.where(Alert.state == state)
        if application_id is not None:
            stmt = stmt.where(Alert.application_id == application_id)
        if service_id is not None:
            stmt = stmt.where(Alert.service_id == service_id)
        if rule is not None:
            stmt = stmt.where(Alert.rule == rule)
        # Alerts have no created_at: an alert is created when it starts firing. id breaks ties.
        stmt = stmt.order_by(Alert.started_at.desc(), Alert.id.desc())
        rows, total = self._paginate_rows(stmt, limit, offset)
        now = datetime.now(timezone.utc)
        return [self._view(*row, now) for row in rows], total

    def get(self, alert_id: str) -> AlertView:
        self._require(Permission.READ)
        row = self.db.execute(self._select().where(Alert.id == alert_id)).first()
        if not row:
            raise NotFoundError("Alert not found")
        return self._view(*row, datetime.now(timezone.utc))
