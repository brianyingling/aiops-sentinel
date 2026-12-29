# Manually testing the API with seed data

A walkthrough for checking the API by hand against the local Docker stack, using the fixed
ids from the dev seed (`backend/app/dev/seed.py`).

## 1. Start the stack and seed it

From the repo root:

```bash
docker compose up -d --build
docker compose exec api python -m app.dev.seed
```

The seed prints every id it uses and is safe to re-run; it only creates rows that are
missing. For a clean slate (for example after approving the seeded remediation), run
`docker compose down -v`, then the two commands above again.

### Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Refusing to seed: APP_ENV is 'production'` | The `api` container was created before `APP_ENV` was added to `docker-compose.yml`, or `APP_ENV` is set to something else in your shell or `.env`. Recreate it with `docker compose up -d`, then seed again. `docker compose exec api printenv APP_ENV` should print `development`. |
| Seeded `checkout-api` shows a different `project_id` than the table below | Your database predates projects: migration `0003` moved existing applications into a `Default` project. That's expected, and seeding still adds `Storefront`. For the exact ids below, reset with `docker compose down -v` and seed again. |
| API container exits with `Revision 0002 needs empty tenant-scoped tables` | The database holds data from before organizations existed. Reset with `docker compose down -v`. |
| `Bind for 0.0.0.0:5432 failed: port is already allocated` | Another container or local Postgres is using the port. `docker ps` shows which container. |

## 2. Shell setup

Run once per terminal (works in zsh and bash):

```bash
API=http://localhost:8000/api/v1
DEMO=00000000-0000-4000-8000-000000000001     # Demo Org
PROJ=00000000-0000-4000-8000-000000000011     # Storefront project in Demo Org
APP=00000000-0000-4000-8000-000000000101      # checkout-api
OTHER=00000000-0000-4000-8000-000000000002    # Other Org
hdr() { echo "-H X-User-ID:$1 -H X-Organization-ID:$2"; }   # usage: $(hdr dev-viewer $DEMO)
pp() { python3 -m json.tool; }                              # pretty-print JSON
```

### Seeded data

| What | Id / `X-User-ID` |
|---|---|
| Demo Org | `00000000-0000-4000-8000-000000000001` |
| Other Org | `00000000-0000-4000-8000-000000000002` |
| Demo Org members, one per role | `dev-owner`, `dev-admin`, `dev-engineer`, `dev-viewer`, `dev-approver` |
| Owner of Other Org | `dev-outsider` |
| Project `Storefront` (Demo Org) | `00000000-0000-4000-8000-000000000011` |
| Project `Other Project` (Other Org) | `00000000-0000-4000-8000-000000000012` |
| Application `checkout-api` (Storefront) | `00000000-0000-4000-8000-000000000101` |
| Application `other-org-api` (Other Project) | `00000000-0000-4000-8000-000000000102` |
| Service `checkout-api` of `checkout-api` | `00000000-0000-4000-8000-000000000111` |
| Service `checkout-worker` of `checkout-api` | `00000000-0000-4000-8000-000000000112` |
| Incident on `checkout-api` | `00000000-0000-4000-8000-000000000201` |
| Pending remediation, to approve as `dev-approver` | `00000000-0000-4000-8000-000000000301` |
| Pending remediation, to approve as `dev-owner` | `00000000-0000-4000-8000-000000000302` |
| Pending remediation, to reject | `00000000-0000-4000-8000-000000000303` |

## 3. Who belongs where

Each user's organizations, and their role in each:

```bash
for u in dev-owner dev-admin dev-engineer dev-viewer dev-approver dev-outsider; do
  echo "$u:"; curl -s $API/organizations -H "X-User-ID: $u" | pp
done
```

## 4. Read seeded data as a Demo Org member

```bash
curl -s $API/projects $(hdr dev-viewer $DEMO) | pp
curl -s "$API/applications?project_id=$PROJ" $(hdr dev-viewer $DEMO) | pp
curl -s $API/applications/$APP $(hdr dev-viewer $DEMO) | pp
curl -s $API/applications/$APP/services $(hdr dev-viewer $DEMO) | pp
curl -s $API/incidents $(hdr dev-viewer $DEMO) | pp
```

## 5. Tenant isolation

Each of these should return `404` with the standard error format
(`{"error": {"code": "not_found", ...}}`):

```bash
curl -s $API/applications $(hdr dev-outsider $DEMO) | pp                                        # not a member of Demo Org
curl -s $API/applications/00000000-0000-4000-8000-000000000101 $(hdr dev-outsider $OTHER) | pp  # Demo's app, from Other Org
curl -s $API/applications/00000000-0000-4000-8000-000000000102 $(hdr dev-viewer $OTHER) | pp    # Demo member trying Other Org
curl -s $API/applications/$APP/services $(hdr dev-outsider $OTHER) | pp                         # Demo's services, from Other Org
curl -s $API/projects/$PROJ $(hdr dev-outsider $OTHER) | pp                                     # Demo's project, from Other Org
```

Control case: the outsider can see their own organization's application.

```bash
curl -s $API/applications/00000000-0000-4000-8000-000000000102 $(hdr dev-outsider $OTHER) | pp
```

## 6. Write data

These change your database, and re-running the seed won't undo them.

```bash
curl -s -X POST $API/projects $(hdr dev-engineer $DEMO) -H 'Content-Type: application/json' \
  -d '{"name":"Payments"}' | pp

curl -s -X POST $API/applications $(hdr dev-engineer $DEMO) -H 'Content-Type: application/json' \
  -d "{\"name\":\"payments-api\",\"environment\":\"staging\",\"project_id\":\"$PROJ\"}" | pp

curl -s -X POST $API/applications/$APP/services $(hdr dev-engineer $DEMO) -H 'Content-Type: application/json' \
  -d '{"name":"checkout-cron"}' | pp

curl -s -X POST $API/incidents/00000000-0000-4000-8000-000000000201/evidence $(hdr dev-engineer $DEMO) \
  -H 'Content-Type: application/json' -d '{"evidence_type":"log","summary":"502s from upstream"}' | pp
```

Creating the same project, application or service name a second time returns `409 conflict`.
Project names are unique per organization, application names per organization, and service
names per application. An application must name a `project_id` in the caller's organization;
another organization's project gets `404`.

## 7. Decide the seeded remediations

The seed creates three pending actions on the demo incident, one per scenario. Each can be
decided once; any later decision returns `409 conflict`. Approval only records the decision
and executes nothing. For fresh pending actions, reset (`docker compose down -v`) and seed again.

```bash
J='Content-Type: application/json'

# 1. An approver approves
curl -s -X POST $API/remediations/00000000-0000-4000-8000-000000000301/approve $(hdr dev-approver $DEMO) \
  -H "$J" -d '{"reason":"capacity looks short","approval_version":"1"}' | pp    # 200
curl -s -X POST $API/remediations/00000000-0000-4000-8000-000000000301/reject $(hdr dev-approver $DEMO) \
  -H "$J" -d '{"reason":"changed my mind","approval_version":"1"}' | pp        # 409: already decided

# 2. An owner approves
curl -s -X POST $API/remediations/00000000-0000-4000-8000-000000000302/approve $(hdr dev-owner $DEMO) \
  -H "$J" -d '{"reason":"restart is low risk","approval_version":"1"}' | pp    # 200

# 3. A rejection
curl -s -X POST $API/remediations/00000000-0000-4000-8000-000000000303/reject $(hdr dev-approver $DEMO) \
  -H "$J" -d '{"reason":"rollback is too risky right now","approval_version":"1"}' | pp   # 200
```

Roles without `decide_remediations` (admin, engineer, viewer) get `403` on any of these, pending
or not; see section 8.

## 8. Roles and permissions

What each role may do is in [`docs/architecture/permissions.md`](../architecture/permissions.md).
A member whose role lacks the permission gets `403 forbidden`, and a non-member still gets `404`.

```bash
# Viewers are read-only
curl -s -X POST $API/projects $(hdr dev-viewer $DEMO) -H 'Content-Type: application/json' \
  -d '{"name":"Nope"}' | pp                                                   # 403

# Engineers build things but can't approve remediations
curl -s -X POST $API/remediations/00000000-0000-4000-8000-000000000301/approve $(hdr dev-engineer $DEMO) \
  -H 'Content-Type: application/json' -d '{"reason":"r","approval_version":"1"}' | pp   # 403

# Approvers can raise incidents, but not create applications
curl -s -X POST $API/incidents $(hdr dev-approver $DEMO) -H 'Content-Type: application/json' \
  -d "{\"application_id\":\"$APP\",\"title\":\"Checkout latency\"}" | pp      # 200
curl -s -X POST $API/applications $(hdr dev-approver $DEMO) -H 'Content-Type: application/json' \
  -d "{\"name\":\"nope\",\"project_id\":\"$PROJ\"}" | pp                     # 403
```

### Members

```bash
curl -s $API/members $(hdr dev-viewer $DEMO) | pp                            # anyone in the org can list

# Admins add, re-role and remove members (but can't grant or touch the owner role)
curl -s -X POST $API/members $(hdr dev-admin $DEMO) -H 'Content-Type: application/json' \
  -d '{"user":"dev-carol","role":"engineer"}' | pp                           # 200; note the user_id
curl -s -X POST $API/members $(hdr dev-admin $DEMO) -H 'Content-Type: application/json' \
  -d '{"user":"dev-dave","role":"owner"}' | pp                               # 403: owners only

CAROL=$(curl -s $API/members $(hdr dev-admin $DEMO) | python3 -c \
  'import json,sys; print(next(m["user_id"] for m in json.load(sys.stdin)["items"] if m["user"]=="dev-carol"))')
curl -s -X PATCH $API/members/$CAROL $(hdr dev-admin $DEMO) -H 'Content-Type: application/json' \
  -d '{"role":"viewer"}' | pp                                                 # 200
curl -s -o /dev/null -w "%{http_code}\n" -X DELETE $API/members/$CAROL $(hdr dev-admin $DEMO)   # 204
```

The last owner can't be demoted or removed (`409 conflict`). Add a second owner first.

## 9. Errors and pagination

```bash
curl -s $API/applications | pp                                              # 401: no X-User-ID
curl -s $API/applications -H 'X-User-ID: dev-viewer' | pp                   # 400: no X-Organization-ID
curl -s "$API/applications?limit=500" $(hdr dev-viewer $DEMO) | pp          # 422: limit above 100
curl -s -X POST $API/applications $(hdr dev-engineer $DEMO) -H 'Content-Type: application/json' \
  -d "{\"name\":\"qa-api\",\"environment\":\"qa\",\"project_id\":\"$PROJ\"}" | pp     # 422: environment must be production, staging or development
curl -s "$API/applications?limit=1&offset=1" $(hdr dev-viewer $DEMO) | pp   # second page of one
```

## Telemetry from the sample app

Generating traffic, injecting failures and querying metrics, logs and traces is covered in
[`../observability/sample-app-telemetry.md`](../observability/sample-app-telemetry.md). Viewing
and interpreting it in Grafana is covered in [`../observability/grafana.md`](../observability/grafana.md).

## Interactive alternative

Open http://localhost:8000/docs. Every endpoint shows `x-user-id` and `x-organization-id`
fields; fill them in with the values above and use **Try it out**.

## Current limitations

- **One role per person per organization.** See the
  [permission table](../architecture/permissions.md) for what each role allows.
- **Identity is a dev placeholder.** The API trusts `X-User-ID` and creates any user it hasn't
  seen. Never expose this stack beyond your machine.
