"""Role-based permissions: a fixed, deterministic table (never an LLM decision).

docs/architecture/permissions.md documents this table; tests/test_permissions.py fails if the two
disagree, so change both together.
"""

import enum

from ..database.models import Role


class Permission(enum.StrEnum):
    READ = "read"  # view anything in the organization, including its members
    MANAGE_RESOURCES = "manage_resources"  # create projects, applications, services
    MANAGE_INCIDENTS = "manage_incidents"  # create incidents, add evidence
    DECIDE_REMEDIATIONS = "decide_remediations"  # approve or reject remediation actions
    MANAGE_MEMBERS = "manage_members"  # add, re-role and remove members (owner role: owners only)
    # System-only: open, update and resolve alerts. Held by the detection worker's SystemContext,
    # never by a role, so no person can write an alert.
    RECORD_DETECTIONS = "record_detections"


_P = Permission
# Permissions only system contexts (tenants/models.py) hold. No role may have them.
SYSTEM_PERMISSIONS: frozenset[Permission] = frozenset({_P.RECORD_DETECTIONS})
ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(_P) - SYSTEM_PERMISSIONS,
    Role.ADMIN: frozenset({_P.READ, _P.MANAGE_RESOURCES, _P.MANAGE_INCIDENTS, _P.MANAGE_MEMBERS}),
    Role.ENGINEER: frozenset({_P.READ, _P.MANAGE_RESOURCES, _P.MANAGE_INCIDENTS}),
    # Approvers decide remediations and can raise incidents/evidence, but can't change resources.
    Role.APPROVER: frozenset({_P.READ, _P.MANAGE_INCIDENTS, _P.DECIDE_REMEDIATIONS}),
    Role.VIEWER: frozenset({_P.READ}),
}


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())
