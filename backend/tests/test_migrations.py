import tempfile
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text


def _cfg(url: str) -> Config:
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", url)  # separate database; env.py prefers this over settings
    return cfg


def test_0002_refuses_to_run_over_legacy_tenant_data():
    url = f"sqlite:///{tempfile.mkdtemp()}/legacy.db"
    cfg = _cfg(url)
    command.upgrade(cfg, "0001")
    with create_engine(url).begin() as conn:
        conn.execute(
            text(
                "INSERT INTO applications (id, tenant_id, name, environment, created_at) "
                "VALUES ('a1', 'demo-tenant', 'legacy', 'dev', CURRENT_TIMESTAMP)"
            )
        )
    with pytest.raises(RuntimeError, match="docker compose down -v"):
        command.upgrade(cfg, "head")


def test_0003_moves_existing_applications_into_a_default_project():
    url = f"sqlite:///{tempfile.mkdtemp()}/backfill.db"
    cfg = _cfg(url)
    command.upgrade(cfg, "0002")
    engine = create_engine(url)
    with engine.begin() as conn:
        for org in ("org-1", "org-2", "org-empty"):
            conn.execute(
                text("INSERT INTO organizations (id, name, created_at) VALUES (:id, :id, CURRENT_TIMESTAMP)"),
                {"id": org},
            )
        for app_id, org in (("a1", "org-1"), ("a2", "org-1"), ("a3", "org-2")):
            conn.execute(
                text(
                    "INSERT INTO applications (id, tenant_id, name, environment, created_at) "
                    "VALUES (:id, :org, :id, 'dev', CURRENT_TIMESTAMP)"
                ),
                {"id": app_id, "org": org},
            )

    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        projects = conn.execute(text("SELECT tenant_id, id, name FROM projects ORDER BY tenant_id")).all()
        assert [(p.tenant_id, p.name) for p in projects] == [("org-1", "Default"), ("org-2", "Default")]
        by_tenant = {p.tenant_id: p.id for p in projects}
        apps = conn.execute(text("SELECT id, tenant_id, project_id FROM applications")).all()
        assert all(a.project_id == by_tenant[a.tenant_id] for a in apps)

    command.downgrade(cfg, "0002")  # data survives the round trip back
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM applications")).scalar() == 3


def _db_at_0003_with_environments(*envs: str) -> tuple[Config, str]:
    url = f"sqlite:///{tempfile.mkdtemp()}/env.db"
    cfg = _cfg(url)
    command.upgrade(cfg, "0003")
    with create_engine(url).begin() as conn:
        conn.execute(text("INSERT INTO organizations (id, name, created_at) VALUES ('o', 'o', CURRENT_TIMESTAMP)"))
        conn.execute(
            text("INSERT INTO projects (id, tenant_id, name, created_at) VALUES ('p', 'o', 'p', CURRENT_TIMESTAMP)")
        )
        for i, env in enumerate(envs):
            conn.execute(
                text(
                    "INSERT INTO applications (id, tenant_id, project_id, name, environment, created_at) "
                    "VALUES (:id, 'o', 'p', :id, :env, CURRENT_TIMESTAMP)"
                ),
                {"id": f"a{i}", "env": env},
            )
    return cfg, url


def test_0004_normalizes_known_environment_aliases():
    raw = ["prod", " Dev ", "STAGING", "stg", "local", "production", "Stage"]
    cfg, url = _db_at_0003_with_environments(*raw)
    command.upgrade(cfg, "head")
    with create_engine(url).connect() as conn:
        rows = dict(conn.execute(text("SELECT id, environment FROM applications")).all())
    assert [rows[f"a{i}"] for i in range(len(raw))] == [
        "production",
        "development",
        "staging",
        "staging",
        "development",
        "production",
        "staging",
    ]


def test_0004_refuses_unknown_environments_and_lists_them():
    cfg, _ = _db_at_0003_with_environments("production", "qa", "uat", "qa")
    with pytest.raises(RuntimeError, match=r"\['qa', 'uat'\]"):
        command.upgrade(cfg, "head")
