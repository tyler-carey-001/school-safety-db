"""Seed reference tables that aren't populated by schema.sqlite.sql itself.

incident_categories is already seeded inline in the schema script (INSERT OR
IGNORE). This just handles `sources`, since each source's metadata (cadence,
URL) is a project-level fact rather than schema, and new sources get added
here as state scrapers come online.
"""

import sqlite3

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
