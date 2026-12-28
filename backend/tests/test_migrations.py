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
