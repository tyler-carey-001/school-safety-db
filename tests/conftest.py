import sqlite3
from pathlib import Path

import pytest

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "sql" / "schema.sqlite.sql"


@pytest.fixture
def conn():
    """Fresh in-memory SQLite DB with schema + seed data, no file I/O."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.executescript(SCHEMA_PATH.read_text())
    c.execute(
        "INSERT OR IGNORE INTO sources (source_id, description, cadence, url) "
        "VALUES ('CRDC', 'CRDC', 'biennial', 'https://civilrightsdata.ed.gov/data')"
    )
    c.commit()
    yield c
    c.close()


@pytest.fixture
def seeded_schools(conn):
    """Two schools in the same district (one reports, one doesn't) + enrollment."""
    from school_safety_db.pipeline import ccd

    schools = [
        {
            "nces_school_id": "010000100001",
            "nces_lea_id": "0100001",
            "name": "Reporter High",
            "district_name": "Test District",
            "state": "FL",
            "city": "Tampa",
            "address": None,
            "zip": None,
            "latitude": None,
            "longitude": None,
            "grade_low": "09",
            "grade_high": "12",
            "school_type": "Regular",
            "is_charter": False,
            "is_magnet": False,
        },
        {
            "nces_school_id": "010000100002",
            "nces_lea_id": "0100001",
            "name": "Silent High",
            "district_name": "Test District",
            "state": "FL",
            "city": "Tampa",
            "address": None,
            "zip": None,
            "latitude": None,
            "longitude": None,
            "grade_low": "09",
            "grade_high": "12",
            "school_type": "Regular",
            "is_charter": False,
            "is_magnet": False,
        },
    ]
    ccd.upsert_schools(conn, schools)
    ccd.upsert_school_years(
        conn,
        [
            {"nces_school_id": "010000100001", "school_year": "2021-22", "enrollment": 1000},
            {"nces_school_id": "010000100002", "school_year": "2021-22", "enrollment": 1000},
        ],
    )
    return conn
