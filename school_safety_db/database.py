"""Raw sqlite3 connection management (no ORM — see CLAUDE.md for why)."""

import sqlite3
from pathlib import Path

from school_safety_db.config import settings

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "sql" / "schema.sqlite.sql"


def get_conn() -> sqlite3.Connection:
    """Open a new connection with the pragmas this project relies on."""
    settings.ensure_directories()
    conn = sqlite3.connect(settings.database_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db() -> None:
    """Create tables (idempotent — schema.sqlite.sql uses IF NOT EXISTS/OR IGNORE).

    Note what this does NOT do: because every statement in schema.sqlite.sql is
    `IF NOT EXISTS`, this can create a missing table but can never add a column
    to an existing one. Schema *changes* go through numbered migrations —
    `school-safety-db migrate`, see school_safety_db/migrations.py. This
    function only stamps the baseline version so migrations know where to start.
    """
    from school_safety_db import migrations

    conn = get_conn()
    try:
        conn.executescript(SCHEMA_PATH.read_text())
        conn.commit()
        migrations.ensure_baseline(conn)
    finally:
        conn.close()
