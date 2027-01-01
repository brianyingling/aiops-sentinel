"""Seed known development data with fixed ids, so the same headers work after every reset.

    docker compose exec api python -m app.dev.seed

Refuses to run unless APP_ENV=development. Re-running is safe: missing rows are created, and
existing rows (including any you have changed, e.g. an approved remediation) are left alone.
"""

import sys
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database.models import (
    Application,
    Incident,
    Membership,
    Organization,
    Project,
    RemediationAction,
    Role,
    Service,
)
from ..database.session import SessionLocal
from ..services import UserService


def _id(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


DEMO_ORG_ID = _id(1)
OTHER_ORG_ID = _id(2)
DEMO_PROJECT_ID = _id(11)
OTHER_PROJECT_ID = _id(12)
DEMO_APP_ID = _id(101)
OTHER_APP_ID = _id(102)
DEMO_API_SERVICE_ID = _id(111)
DEMO_WORKER_SERVICE_ID = _id(112)  # never sends telemetry: shows as "never seen", not as an alert
DEMO_INVENTORY_SERVICE_ID = _id(113)  # the sample inventory-api, so detection watches both sample services
DEMO_INCIDENT_ID = _id(201)
# Pending remediation actions on the demo incident, one per scenario, so each can be tried on a fresh
# seed. (A decided action stays decided: re-running the seed never resets it.)
DEMO_REMEDIATION_ID = _id(301)  # for dev-approver to approve
DEMO_REMEDIATION_FOR_OWNER_ID = _id(302)  # for dev-owner to approve
DEMO_REMEDIATION_TO_REJECT_ID = _id(303)  # for rejecting
REMEDIATIONS = [
    # (id, label, action_type, parameters, risk_level, rationale)
    (
        DEMO_REMEDIATION_ID,
        "pending remediation (approve as dev-approver)",
        "scale_service",
        {"replicas_delta": 1},
        "medium",
        "Seeded: for dev-approver to approve. Approving executes nothing.",
    ),
    (
        DEMO_REMEDIATION_FOR_OWNER_ID,
        "pending remediation (approve as dev-owner)",
        "restart_service",
        {"service": "checkout-worker"},
        "low",
        "Seeded: for dev-owner to approve. Approving executes nothing.",
    ),
    (
        DEMO_REMEDIATION_TO_REJECT_ID,
        "pending remediation (reject)",
        "rollback_deployment",
        {"to_version": "v41"},
        "high",
        "Seeded: for rejecting.",
    ),
]

# (X-User-ID, organization, role). One member of Demo Org per role, plus an outsider who owns
# Other Org, for trying cross-tenant access by hand.
MEMBERS = [
    ("dev-owner", DEMO_ORG_ID, Role.OWNER),
    ("dev-admin", DEMO_ORG_ID, Role.ADMIN),
    ("dev-engineer", DEMO_ORG_ID, Role.ENGINEER),
    ("dev-viewer", DEMO_ORG_ID, Role.VIEWER),
    ("dev-approver", DEMO_ORG_ID, Role.APPROVER),
    ("dev-outsider", OTHER_ORG_ID, Role.OWNER),
]


class NotDevelopmentError(RuntimeError):
    pass


def ensure_development() -> None:
    if settings.app_env != "development":
        raise NotDevelopmentError(
            f"Refusing to seed: APP_ENV is {settings.app_env!r}, not 'development'. "
            "The seed creates well-known users and must never run against a real database."
        )


@dataclass
class SeedResult:
    created: list[str]
    existing: list[str]


def _ensure(db: Session, result: SeedResult, model, id_: str, label: str, **fields) -> None:
    if db.get(model, id_) is None:
        db.add(model(id=id_, **fields))
        db.flush()
        result.created.append(label)
    else:
        result.existing.append(label)


def seed(db: Session) -> SeedResult:
    ensure_development()
    result = SeedResult(created=[], existing=[])

    _ensure(db, result, Organization, DEMO_ORG_ID, "organization Demo Org", name="Demo Org")
    _ensure(db, result, Organization, OTHER_ORG_ID, "organization Other Org", name="Other Org")

    users = UserService(db)
    for external_id, org_id, role in MEMBERS:
        user = users.get_or_create(external_id)
        membership = db.scalar(
            select(Membership).where(Membership.user_id == user.id, Membership.organization_id == org_id)
        )
        label = f"membership {external_id} ({role.value})"
        if membership is None:
            db.add(Membership(organization_id=org_id, user_id=user.id, role=role))
            db.flush()
            result.created.append(label)
        else:
            result.existing.append(label)

    # Not named "Default": migration 0003 creates a "Default" project (random id) in organizations
    # that already had applications, and project names are unique per organization.
    _ensure(db, result, Project, DEMO_PROJECT_ID, "project Storefront", tenant_id=DEMO_ORG_ID, name="Storefront")
    _ensure(
        db, result, Project, OTHER_PROJECT_ID, "project Other Project", tenant_id=OTHER_ORG_ID, name="Other Project"
    )
    _ensure(
        db,
        result,
        Application,
        DEMO_APP_ID,
        "application checkout-api",
        tenant_id=DEMO_ORG_ID,
        project_id=DEMO_PROJECT_ID,
        name="checkout-api",
        environment="development",
    )
    _ensure(
        db,
        result,
        Application,
        OTHER_APP_ID,
        "application other-org-api",
        tenant_id=OTHER_ORG_ID,
        project_id=OTHER_PROJECT_ID,
        name="other-org-api",
        environment="development",
    )
    _ensure(
        db,
        result,
        Service,
        DEMO_API_SERVICE_ID,
        "service checkout-api",
        tenant_id=DEMO_ORG_ID,
        application_id=DEMO_APP_ID,
        name="checkout-api",
    )
    _ensure(
        db,
        result,
        Service,
        DEMO_WORKER_SERVICE_ID,
        "service checkout-worker",
        tenant_id=DEMO_ORG_ID,
        application_id=DEMO_APP_ID,
        name="checkout-worker",
    )
    _ensure(
        db,
        result,
        Service,
        DEMO_INVENTORY_SERVICE_ID,
        "service inventory-api",
        tenant_id=DEMO_ORG_ID,
        application_id=DEMO_APP_ID,
        name="inventory-api",
    )
    _ensure(
        db,
        result,
        Incident,
        DEMO_INCIDENT_ID,
        "incident on checkout-api",
        tenant_id=DEMO_ORG_ID,
        application_id=DEMO_APP_ID,
        title="Elevated 5xx on checkout-api",
        severity="critical",
    )
    for action_id, label, action_type, parameters, risk_level, rationale in REMEDIATIONS:
        _ensure(
            db,
            result,
            RemediationAction,
            action_id,
            label,
            tenant_id=DEMO_ORG_ID,
            incident_id=DEMO_INCIDENT_ID,
            action_type=action_type,
            parameters=parameters,
            risk_level=risk_level,
            rationale=rationale,
        )

    db.commit()
    return result


def _summary(result: SeedResult) -> str:
    lines = [f"Created {len(result.created)}, already present {len(result.existing)}."]
    lines += [f"  + {label}" for label in result.created]
    lines += [
        "",
        f"Demo Org   X-Organization-ID: {DEMO_ORG_ID}",
        f"Other Org  X-Organization-ID: {OTHER_ORG_ID}",
        "",
        "Users (X-User-ID): " + ", ".join(m[0] for m in MEMBERS),
        f"Demo project (Storefront): {DEMO_PROJECT_ID}",
        f"Other project:             {OTHER_PROJECT_ID}",
        f"Demo application: {DEMO_APP_ID}",
        f"Demo services:    {DEMO_API_SERVICE_ID} (checkout-api), {DEMO_WORKER_SERVICE_ID} (checkout-worker),",
        f"                  {DEMO_INVENTORY_SERVICE_ID} (inventory-api)",
        f"Demo incident:    {DEMO_INCIDENT_ID}",
        "Pending remediation actions:",
        f"  {DEMO_REMEDIATION_ID}  approve as dev-approver",
        f"  {DEMO_REMEDIATION_FOR_OWNER_ID}  approve as dev-owner",
        f"  {DEMO_REMEDIATION_TO_REJECT_ID}  reject (any approver or owner)",
    ]
    return "\n".join(lines)


def main() -> int:
    try:
        with SessionLocal() as db:
            print(_summary(seed(db)))
    except NotDevelopmentError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
