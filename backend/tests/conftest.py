import os
import tempfile

# Must be set before app modules import the engine. TEST_DATABASE_URL opts into a real database
# (CI uses Postgres); otherwise each run gets a throwaway SQLite file.
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
else:
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def _migrate() -> None:
    # Build the schema from migrations, exactly as deployments do. Going to base first gives a
    # reused database (e.g. local Postgres) a clean slate and exercises every downgrade.
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.attributes["configure_logger"] = False  # keep pytest's logging setup
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


_migrate()


@pytest.fixture()
def client():
    return TestClient(app)


def as_user(external_id: str) -> dict:
    """Headers for an authenticated user acting in no organization (dev identity)."""
    return {"X-User-ID": external_id}


_tenants: dict[str, dict] = {}


def as_tenant(name: str) -> dict:
    """Headers for the owner of organization `name`, created on first use and reused after.

    Tests share one database, so a distinct name per test keeps data isolated.
    """
    if name not in _tenants:
        user = as_user(f"user-{name}")
        r = TestClient(app).post("/api/v1/organizations", json={"name": name}, headers=user)
        assert r.status_code == 200, r.text
        _tenants[name] = {**user, "X-Organization-ID": r.json()["id"]}
    return dict(_tenants[name])


_projects: dict[str, str] = {}


def project_id(headers: dict) -> str:
    """A project in the headers' organization, created on first use and reused after."""
    org = headers["X-Organization-ID"]
    if org not in _projects:
        r = TestClient(app).post("/api/v1/projects", json={"name": "Test Project"}, headers=headers)
        assert r.status_code == 200, r.text
        _projects[org] = r.json()["id"]
    return _projects[org]


def create_app(client, headers: dict, name: str, **fields):
    """POST an application into the organization's test project; returns the response."""
    payload = {"name": name, "project_id": project_id(headers), **fields}
    return client.post("/api/v1/applications", json=payload, headers=headers)


def insert_alert(tenant_id: str, application_id: str, service_id: str, **fields) -> str:
    """Insert an alert directly, since only the detection worker creates them; returns its id."""
    from datetime import datetime, timezone

    from app.database.models import Alert, AlertRule, AlertSeverity, AlertState
    from app.database.session import SessionLocal

    started = fields.pop("started_at", datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc))
    values = dict(
        rule=AlertRule.ERROR_RATE,
        dependency="",
        severity=AlertSeverity.WARNING,
        state=AlertState.FIRING,
        summary="12.0% of 600 requests failed (above the 5.0% threshold).",
        observed_value=0.12,
        threshold=0.05,
        window_seconds=300,
        query='sum(increase(http_server_request_duration_seconds_count{service_name="svc"}[1m]))',
        evidence={"requests": 600, "errors": 72},
        started_at=started,
        last_evaluated_at=started,
    )
    values.update(fields)
    with SessionLocal() as db:
        alert = Alert(tenant_id=tenant_id, application_id=application_id, service_id=service_id, **values)
        db.add(alert)
        db.commit()
        return alert.id
