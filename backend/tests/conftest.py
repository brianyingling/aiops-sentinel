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
