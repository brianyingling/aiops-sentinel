import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database.session import SessionLocal
from tests.conftest import as_tenant, create_app, project_id


@pytest.mark.parametrize("env", ["production", "staging", "development"])
def test_allowed_environments(client, env):
    r = create_app(client, as_tenant("env-ok"), f"app-{env}", environment=env)
    assert r.status_code == 200 and r.json()["environment"] == env


def test_environment_defaults_to_production(client):
    assert create_app(client, as_tenant("env-default"), "defaulted").json()["environment"] == "production"


@pytest.mark.parametrize("env", ["prod", "Production", "qa", "", "production "])
def test_other_environments_are_422(client, env):
    r = create_app(client, as_tenant("env-bad"), f"bad-{uuid.uuid4()}", environment=env)
    assert r.status_code == 422
    detail = r.json()["error"]["details"][0]
    assert detail["loc"] == ["body", "environment"]
    assert "'production', 'staging' or 'development'" in detail["msg"]


def test_database_rejects_unknown_environment():
    h = as_tenant("env-db")
    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.execute(
            text(
                "INSERT INTO applications (id, tenant_id, project_id, name, environment, created_at) "
                "VALUES (:id, :org, :proj, :name, 'qa', CURRENT_TIMESTAMP)"
            ),
            {"id": str(uuid.uuid4()), "org": h["X-Organization-ID"], "proj": project_id(h), "name": "raw"},
        )
        db.commit()
