import os
import tempfile

# Must be set before app modules import the engine.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    return TestClient(app)


def as_tenant(tenant_id: str) -> dict:
    return {"X-Tenant-ID": tenant_id}
