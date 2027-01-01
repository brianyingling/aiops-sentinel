# Roles and permissions

Every request acts in one organization, as the caller's membership role there. What a role
may do is a fixed table in code (`backend/app/tenants/permissions.py`), checked by the
service layer before any data is read or changed. Authorization is deterministic backend
logic, never an AI or LLM decision.

`backend/tests/test_permissions.py` reads the table below and fails if it differs from the code.
Change both together.

## Permission table

| Permission | What it allows | owner | admin | engineer | approver | viewer |
|---|---|:-:|:-:|:-:|:-:|:-:|
| `read` | View anything in the organization, including its members | ✓ | ✓ | ✓ | ✓ | ✓ |
| `manage_resources` | Create projects, applications and services | ✓ | ✓ | ✓ | | |
| `manage_incidents` | Create incidents and add evidence | ✓ | ✓ | ✓ | ✓ | |
| `decide_remediations` | Approve or reject remediation actions | ✓ | | | ✓ | |
| `manage_members` | Add members, change their roles, remove them | ✓ | ✓ | | | |

### Why it looks like this

- **Separation of duties for remediations.** Only approvers and owners can approve or reject.
  Engineers and admins, the people who build systems and propose fixes, can't sign off their
  own changes. The roadmap requires that "a permitted human approves the exact action".
- **Owners can approve.** Each person has exactly one role per organization, so in a small team
  where the owner is the only senior person, nobody could approve otherwise.
- **Approvers can raise incidents and add evidence.** Approvers are often on-call or
  incident leads, and recording what they observe shouldn't need a second role. They still
  can't change projects, applications or services.
- **Viewers are read-only.**

### System permissions

Background processes act in an organization through a `SystemContext`
(`backend/app/tenants/models.py`) instead of a membership. It carries an explicit permission set
rather than a role, and only background entry points build one, never request handling. These
permissions exist only for such contexts; no role holds them, so no person can perform them
through the API.

| System permission | What it allows | Held by |
|---|---|---|
| `record_detections` | Open, update and resolve alerts, and store detection state | The detection worker (`system:detector`), which also holds `read` |

## Member management rules

These apply on top of `manage_members`:

- **Only owners can grant the owner role**, change an owner's role, or remove an owner.
  Admins manage everyone else.
- **An organization always keeps at least one owner.** Demoting or removing the last owner
  returns `409 conflict`.
- Adding someone by `X-User-ID` who has never sent a request creates their user record then,
  as their first sign-in would.

Endpoints, all acting in the organization chosen by `X-Organization-ID`:

| Method and path | Permission | Notes |
|---|---|---|
| `GET /api/v1/members` | `read` | Paginated; returns `user_id`, `user` (the `X-User-ID`) and `role` |
| `POST /api/v1/members` | `manage_members` | Body `{"user": "<X-User-ID>", "role": "engineer"}`; `409` if already a member |
| `PATCH /api/v1/members/{user_id}` | `manage_members` | Body `{"role": "viewer"}` |
| `DELETE /api/v1/members/{user_id}` | `manage_members` | `204`; the removed user then gets `404` for the organization |

## Error responses

| Situation | Response |
|---|---|
| No `X-User-ID` | `401 unauthorized` |
| No `X-Organization-ID` | `400 bad_request` |
| Not a member of the organization (or it doesn't exist) | `404 not_found`, identical either way so organization ids can't be probed |
| A member whose role lacks the permission | `403 forbidden`, e.g. `Your role (viewer) does not allow this action` |

Permission is checked before the target is looked up. So a viewer approving a remediation id
that doesn't exist gets `403`, not `404`; as a member they learn nothing new either way.

## Adding a permission or role

1. Add it to `Permission` / `ROLE_PERMISSIONS` in `backend/app/tenants/permissions.py`.
2. Call `self._require(Permission.X)` at the top of each service method it governs. Every
   method of a `TenantService` must require some permission.
3. Update the table above. The test fails until code and doc agree.
4. Add role cases to `backend/tests/test_permissions.py`.

New roles also need a migration: `memberships.role` has a database check constraint listing
the allowed values.
