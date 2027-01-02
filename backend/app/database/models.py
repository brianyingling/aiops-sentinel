import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .session import Base


def new_id():
    return str(uuid.uuid4())


def now():
    return datetime.now(timezone.utc)


class Role(enum.StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    ENGINEER = "engineer"
    VIEWER = "viewer"
    APPROVER = "approver"


class Environment(enum.StrEnum):
    """Where an application runs. A fixed set so grouping, detection and dashboards agree."""

    PRODUCTION = "production"
    STAGING = "staging"
    DEVELOPMENT = "development"


class Organization(Base):
    """The tenant boundary. Every tenant-scoped row's `tenant_id` references organizations.id."""

    __tablename__ = "organizations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # Identity-provider subject (the OIDC `sub` claim; for now the dev X-User-ID header).
    external_id: Mapped[str] = mapped_column(String(255), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Membership(Base):
    __tablename__ = "memberships"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[Role] = mapped_column(
        Enum(
            Role,
            name="role",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda e: [m.value for m in e],
        )
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)


# Tenant-aware references: every parent has UNIQUE (tenant_id, id), and children reference it with a
# composite (tenant_id, parent_id) foreign key. The database then rejects a child whose parent belongs
# to another organization, independent of service-layer checks.


def _tenant_fk(child_column: str, parent_table: str, name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", child_column], [f"{parent_table}.tenant_id", f"{parent_table}.id"], name=name
    )


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("tenant_id", "name"), UniqueConstraint("tenant_id", "id"))


class Application(Base):
    __tablename__ = "applications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    environment: Mapped[Environment] = mapped_column(
        Enum(
            Environment,
            name="environment",
            native_enum=False,
            create_constraint=True,
            length=40,
            values_callable=lambda e: [m.value for m in e],
        ),
        default=Environment.PRODUCTION,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        Index("ix_app_tenant_name", "tenant_id", "name", unique=True),
        UniqueConstraint("tenant_id", "id"),
        _tenant_fk("project_id", "projects", "fk_applications_tenant_project"),
    )


class Service(Base):
    """A deployable component of an application (e.g. api, worker). `name` is meant to match the
    OpenTelemetry `service.name` the component reports."""

    __tablename__ = "services"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    application_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint("application_id", "name"),
        # Lets children (alerts) reference a service together with its application and tenant, so
        # the database rejects a service paired with another application or organization.
        UniqueConstraint("tenant_id", "application_id", "id"),
        _tenant_fk("application_id", "applications", "fk_services_tenant_application"),
    )


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    application_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(300))
    severity: Mapped[str] = mapped_column(String(20), default="warning")
    status: Mapped[str] = mapped_column(String(30), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        _tenant_fk("application_id", "applications", "fk_incidents_tenant_application"),
    )


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    incident_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence_type: Mapped[str] = mapped_column(String(40))
    summary: Mapped[str] = mapped_column(Text)
    source_ref: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (_tenant_fk("incident_id", "incidents", "fk_evidence_tenant_incident"),)


class RemediationAction(Base):
    __tablename__ = "remediation_actions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    incident_id: Mapped[str] = mapped_column(String(36), index=True)
    action_type: Mapped[str] = mapped_column(String(60))
    parameters: Mapped[dict] = mapped_column(JSON, default=dict)
    rationale: Mapped[str] = mapped_column(Text)
    risk_level: Mapped[str] = mapped_column(String(20), default="medium")
    status: Mapped[str] = mapped_column(String(30), default="pending_approval")
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (_tenant_fk("incident_id", "incidents", "fk_remediation_actions_tenant_incident"),)


class AlertRule(enum.StrEnum):
    """Detection rules (app/detection/rules.py). Stored with a check constraint, so adding one needs
    a migration."""

    ERROR_RATE = "error_rate"
    LATENCY_P95 = "latency_p95"
    TRAFFIC_DROP = "traffic_drop"
    MISSING_HEARTBEAT = "missing_heartbeat"
    DEPENDENCY_FAILURE = "dependency_failure"


class AlertSeverity(enum.StrEnum):
    WARNING = "warning"
    CRITICAL = "critical"


class AlertState(enum.StrEnum):
    FIRING = "firing"
    RESOLVED = "resolved"


def _str_enum(enum_cls: type[enum.StrEnum], name: str, length: int) -> Enum:
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=length,
        values_callable=lambda e: [m.value for m in e],
    )


class Alert(Base):
    """A deterministic detection result for one service: which rule breached, what was observed, the
    threshold, the window, the exact query and a snapshot of the data points it was based on.

    At most one alert per (tenant, service, rule, dependency) is firing at a time; repeat breaches
    update it. `dependency` is the downstream service for dependency_failure and "" otherwise
    (not NULL, so the open-alert unique index treats "no dependency" as one value).
    """

    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    application_id: Mapped[str] = mapped_column(String(36), index=True)
    service_id: Mapped[str] = mapped_column(String(36), index=True)
    rule: Mapped[AlertRule] = mapped_column(_str_enum(AlertRule, "alert_rule", 40))
    dependency: Mapped[str] = mapped_column(String(200), default="")
    severity: Mapped[AlertSeverity] = mapped_column(_str_enum(AlertSeverity, "alert_severity", 20))
    state: Mapped[AlertState] = mapped_column(_str_enum(AlertState, "alert_state", 20), default=AlertState.FIRING)
    summary: Mapped[str] = mapped_column(Text)
    observed_value: Mapped[float] = mapped_column()
    threshold: Mapped[float] = mapped_column()
    window_seconds: Mapped[int] = mapped_column()
    query: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set while the alert is firing but its rule has too little data to judge (e.g. traffic
    # stopped during an outage). The alert is held open, not resolved; cleared by the next real
    # evaluation.
    data_missing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "application_id", "service_id"],
            ["services.tenant_id", "services.application_id", "services.id"],
            name="fk_alerts_tenant_application_service",
        ),
        _tenant_fk("application_id", "applications", "fk_alerts_tenant_application"),
        Index(
            "uq_alerts_one_firing",
            "tenant_id",
            "service_id",
            "rule",
            "dependency",
            unique=True,
            sqlite_where=text("state = 'firing'"),
            postgresql_where=text("state = 'firing'"),
        ),
        Index("ix_alerts_tenant_started", "tenant_id", "started_at"),
    )


class DetectionTrack(Base):
    """The detection worker's memory for one (tenant, service, rule, dependency) between cycles, so a
    restart doesn't reset it: the hysteresis counters (app/detection/hysteresis.py) and, for
    missing_heartbeat, when the service last reported.

    Whether the track is firing is not stored here: it is whether a firing alert exists, so the two
    can't disagree.
    """

    __tablename__ = "detection_tracks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    application_id: Mapped[str] = mapped_column(String(36), index=True)
    service_id: Mapped[str] = mapped_column(String(36), index=True)
    rule: Mapped[AlertRule] = mapped_column(_str_enum(AlertRule, "alert_rule", 40))
    dependency: Mapped[str] = mapped_column(String(200), default="")
    breaches: Mapped[int] = mapped_column(default=0)  # consecutive breaching evaluations
    clears: Mapped[int] = mapped_column(default=0)  # consecutive clear evaluations
    # missing_heartbeat only: the newest telemetry time seen, kept after the series leaves Prometheus.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The evaluation time (an interval boundary) the counters last advanced at. An evaluation at or
    # before it is ignored, so a restart or an overlapping run can't count one minute twice.
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "application_id", "service_id"],
            ["services.tenant_id", "services.application_id", "services.id"],
            name="fk_detection_tracks_tenant_application_service",
        ),
        UniqueConstraint("tenant_id", "service_id", "rule", "dependency"),
    )


class DetectionSetting(Base):
    """One service's settings for one rule (app/detection/settings.py): whether it runs and the
    parameters that differ from the defaults. `params` holds only overrides, so parameters left
    alone follow the defaults in code. No row means the rule runs with its defaults.
    """

    __tablename__ = "detection_settings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    application_id: Mapped[str] = mapped_column(String(36), index=True)
    service_id: Mapped[str] = mapped_column(String(36), index=True)
    rule: Mapped[AlertRule] = mapped_column(_str_enum(AlertRule, "alert_rule", 40))
    enabled: Mapped[bool] = mapped_column(default=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "application_id", "service_id"],
            ["services.tenant_id", "services.application_id", "services.id"],
            name="fk_detection_settings_tenant_application_service",
        ),
        UniqueConstraint("tenant_id", "service_id", "rule"),
    )
