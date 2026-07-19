import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    """FastAPI TestClient wired to a throwaway file-based SQLite DB.

    `settings` is a single shared singleton instance — every module did
    `from school_safety_db.config import settings`, binding the same object,
    so mutating its attributes here is visible everywhere without needing to
    monkeypatch each module's bound name separately.
    """
    from school_safety_db.config import settings

    db_path = tmp_path / "test.db"
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{db_path}")

    from school_safety_db.database import get_conn, init_db
    from school_safety_db.pipeline.seed import seed_reference_tables

    init_db()
    conn = get_conn()
    seed_reference_tables(conn)
    conn.close()

    from school_safety_db.web.api import app

    return TestClient(app), get_conn
