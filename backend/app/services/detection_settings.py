"""Per-service detection settings, as members see and change them (Step 5, part 3b).

The worker reads the same rows through DetectionService.rule_settings().
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from ..database.models import AlertRule, DetectionSetting, Service
from ..detection.settings import SETTINGS, RuleSettings
from ..tenants.permissions import Permission
from .base import TenantService
from .errors import NotFoundError


@dataclass(frozen=True)
class RuleSettingsView:
    enabled: bool
    effective: dict[str, Any]
    defaults: dict[str, Any]
    overrides: dict[str, Any]


@dataclass(frozen=True)
class DetectionSettingsView:
    service_id: str
    rules: dict[AlertRule, RuleSettingsView]
    updated_at: datetime | None
    updated_by: str | None  # user id of the last change, None if never changed


class DetectionSettingsService(TenantService):
    def _service(self, application_id: str, service_id: str) -> Service:
        service = self.db.scalar(
            select(Service).where(
                Service.tenant_id == self.tenant_id,
                Service.application_id == application_id,
                Service.id == service_id,
            )
        )
        if service is None:
            raise NotFoundError("Service not found")
        return service

    def _rows(self, service_id: str) -> dict[AlertRule, DetectionSetting]:
        rows = self.db.scalars(
            select(DetectionSetting).where(
                DetectionSetting.tenant_id == self.tenant_id, DetectionSetting.service_id == service_id
            )
        )
        return {row.rule: row for row in rows}

    def _view(self, service_id: str) -> DetectionSettingsView:
        rows = self._rows(service_id)
        rules = {}
        for rule, model in SETTINGS.items():
            row = rows.get(rule)
            overrides = dict(row.params) if row else {}
            defaults = model.defaults()
            rules[rule] = RuleSettingsView(
                enabled=row.enabled if row else True,
                effective={**defaults, **overrides},
                defaults=defaults,
                overrides=overrides,
            )
        latest = max(rows.values(), key=lambda r: r.updated_at, default=None)
        updated_at = latest.updated_at if latest else None
        if updated_at is not None and updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes
        return DetectionSettingsView(service_id, rules, updated_at, latest.updated_by if latest else None)

    def get(self, application_id: str, service_id: str) -> DetectionSettingsView:
        self._require(Permission.READ)
        self._service(application_id, service_id)
        return self._view(service_id)

    def replace(
        self, application_id: str, service_id: str, settings: dict[AlertRule, RuleSettings]
    ) -> DetectionSettingsView:
        """Replace all of the service's settings: a rule left out goes back to its defaults.

        Every rule gets a row, so who changed the settings last is kept even after a reset.
        """
        self._require(Permission.MANAGE_RESOURCES)
        service = self._service(application_id, service_id)
        rows = self._rows(service_id)
        now = datetime.now(timezone.utc)
        for rule, model in SETTINGS.items():
            chosen = settings.get(rule) or model()
            row = rows.get(rule)
            if row is None:
                row = DetectionSetting(
                    tenant_id=self.tenant_id,
                    application_id=service.application_id,
                    service_id=service.id,
                    rule=rule,
                )
                self.db.add(row)
            row.enabled, row.params = chosen.enabled, chosen.overrides()
            row.updated_at, row.updated_by = now, self.ctx.actor
        self.db.commit()
        return self._view(service_id)
