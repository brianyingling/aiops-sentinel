import os
import tempfile

# Must be set before app modules import the engine.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def _migrate() -> None:
    # Build the test schema from migrations, exactly as deployments do.
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.attributes["configure_logger"] = False  # keep pytest's logging setup
    command.upgrade(cfg, "head")


_migrate()


@pytest.fixture()
def client():
    return TestClient(app)


def as_tenant(tenant_id: str) -> dict:
    return {"X-Tenant-ID": tenant_id}
