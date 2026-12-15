"""Seed reference tables that aren't populated by schema.sqlite.sql itself.

incident_categories is already seeded inline in the schema script (INSERT OR
IGNORE). This just handles `sources`, since each source's metadata (cadence,
URL) is a project-level fact rather than schema, and new sources get added
here as state scrapers come online.
"""

import sqlite3
from pathlib import Path

SOURCES = [
    (
        "CRDC",
        "US Dept. of Education Civil Rights Data Collection",
        "biennial",
        "https://civilrightsdata.ed.gov/data",
    ),
]


def seed_reference_tables(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO sources (source_id, description, cadence, url) "
        "VALUES (?, ?, ?, ?)",
        SOURCES,
    )
    conn.commit()


SAMPLE_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "sample.sql"


def load_sample(conn: sqlite3.Connection, path: Path = SAMPLE_FIXTURE) -> dict[str, int]:
    """Load the checked-in sample (about 216 schools across NV, RI and DE).

    For local runs, Docker and CI only. The fixture holds whole districts
    whose scores and rankings were copied from a full national run; see
    scripts/build_sample_fixture.py. Refuses to load into a DB that already
    has schools, so it can't mix with real data.
    """
    if conn.execute("SELECT COUNT(*) FROM schools").fetchone()[0]:
        raise RuntimeError("database already has schools; seed-sample needs an empty DB")
    conn.executescript(path.read_text())
    return {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("schools", "incidents", "scores", "geo_rankings")
    }
