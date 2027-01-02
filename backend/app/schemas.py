from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .database.models import AlertRule, AlertSeverity, AlertState, Environment, Role
from .detection.settings import (
    DependencyFailureSettings,
    ErrorRateSettings,
    LatencyP95Settings,
    MissingHeartbeatSettings,
    RuleSettings,
    TrafficDropSettings,
)

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class OrganizationOut(BaseModel):
    id: str
    name: str
    role: str  # the caller's role in this organization


class MemberCreate(BaseModel):
    user: str = Field(min_length=1, max_length=255, description="The member's X-User-ID (identity-provider subject)")
    role: Role


class MemberUpdate(BaseModel):
    role: Role


class MemberOut(BaseModel):
    user_id: str
    user: str
    role: Role


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str


class ApplicationCreate(BaseModel):
    project_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=200)
    environment: Environment = Environment.PRODUCTION


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    name: str
    environment: Environment


class ServiceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    application_id: str
    name: str


class IncidentCreate(BaseModel):
    application_id: str
    title: str = Field(min_length=1, max_length=300)
    severity: str = "warning"


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    application_id: str
    title: str
    severity: str
    status: str


class EvidenceCreate(BaseModel):
    evidence_type: str
    summary: str
    source_ref: dict[str, Any] = {}


class ApprovalDecision(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    approval_version: str


class AlertLinks(BaseModel):
    """Browser links to the telemetry behind an alert, over its time range (app/detection/links.py)."""

    dashboard: str = Field(description="The Service overview dashboard for this service and environment")
    explore: str = Field(description="The rule's PromQL in Grafana Explore")
    prometheus: str = Field(description="The rule's PromQL in the Prometheus UI")
    traces: str | None = Field(
        description="Tempo search for failing or slow requests; null for rules with nothing to trace"
    )


class AlertOut(BaseModel):
    id: str
    application_id: str
    service_id: str
    service_name: str
    environment: Environment
    rule: AlertRule
    dependency: str = Field(description='The downstream service for dependency_failure, otherwise ""')
    severity: AlertSeverity
    state: AlertState
    summary: str
    observed_value: float = Field(description="The worst reading while firing, in the rule's unit")
    threshold: float
    window_seconds: int
    query: str = Field(description="The PromQL behind observed_value")
    started_at: datetime
    last_evaluated_at: datetime
    resolved_at: datetime | None
    data_missing_since: datetime | None = Field(
        description="Set while the alert is held open because its rule has too little data to judge"
    )
    links: AlertLinks

    @field_validator("started_at", "last_evaluated_at", "resolved_at", "data_missing_since")
    @classmethod
    def _as_utc(cls, value: datetime | None) -> datetime | None:
        # SQLite returns naive datetimes; every alert time is stored as UTC.
        return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


class AlertDetailOut(AlertOut):
    evidence: dict[str, Any] = Field(description="The numbers and data points behind observed_value")


class DetectionSettingsIn(BaseModel):
    """A service's complete detection settings. PUT replaces them all: a rule left out, and any
    parameter left out, goes back to its default, so `{}` resets everything."""

    model_config = ConfigDict(extra="forbid")

    error_rate: ErrorRateSettings | None = None
    latency_p95: LatencyP95Settings | None = None
    traffic_drop: TrafficDropSettings | None = None
    missing_heartbeat: MissingHeartbeatSettings | None = None
    dependency_failure: DependencyFailureSettings | None = None

    def by_rule(self) -> dict[AlertRule, RuleSettings]:
        return {AlertRule(name): value for name in type(self).model_fields if (value := getattr(self, name))}


class RuleSettingsOut(BaseModel):
    enabled: bool
    effective: dict[str, float | int] = Field(description="What the detector uses: defaults with overrides applied")
    defaults: dict[str, float | int]
    overrides: dict[str, float | int]


class DetectionSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    service_id: str
    rules: dict[AlertRule, RuleSettingsOut]
    updated_at: datetime | None = Field(description="Null until the settings are first changed")
    updated_by: str | None = Field(description="User id of the last change")
