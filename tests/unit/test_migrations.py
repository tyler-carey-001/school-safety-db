"""Tests for the numbered-migration runner.

The bug class these guard against: `init_db()` is all CREATE TABLE IF NOT
EXISTS, so it silently does nothing to an existing table. Every one of these
tests is about that gap — a migration must actually reach a deployed database,
must not be replayed against one that predates the system, and the schema file
and the migration chain must not drift apart.
"""

import sqlite3
from pathlib import Path

import pytest

from school_safety_db import migrations

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "schema.sqlite.sql"


@pytest.fixture
def migdir(tmp_path):
    d = tmp_path / "migrations"
    d.mkdir()
    return d


def write(directory: Path, name: str, sql: str) -> Path:
    p = directory / name
    p.write_text(sql)
    return p


# ---------------------------------------------------------------- discovery


def test_discovers_in_version_order_not_lexical(migdir):
    # 010 sorts before 002 lexically only if zero-padding is ignored; the real
    # trap is 100 vs 99, which sorts wrong as strings.
    write(migdir, "002_second.sql", "SELECT 1;")
    write(migdir, "099_ninetynine.sql", "SELECT 1;")
    write(migdir, "100_hundred.sql", "SELECT 1;")
    write(migdir, "001_first.sql", "SELECT 1;")

    assert [m.version for m in migrations.discover_migrations(migdir)] == [1, 2, 99, 100]


def test_rejects_duplicate_version(migdir):
    write(migdir, "001_alpha.sql", "SELECT 1;")
    write(migdir, "001_beta.sql", "SELECT 1;")

    with pytest.raises(ValueError, match="Duplicate migration version 1"):
        migrations.discover_migrations(migdir)


def test_rejects_unparseable_filename(migdir):
    write(migdir, "add_a_column.sql", "SELECT 1;")

    with pytest.raises(ValueError, match="Bad migration filename"):
        migrations.discover_migrations(migdir)


def test_missing_directory_is_not_an_error(tmp_path):
    assert migrations.discover_migrations(tmp_path / "nope") == []


# ---------------------------------------------------------------- baseline


def test_existing_db_without_schema_version_is_stamped_at_zero_not_replayed(conn, migdir):
    """The production case. A DB built by the old init_db() already has the v0
    tables; replaying 001 against it would fail on a duplicate column."""
    write(migdir, "001_add_col.sql", "ALTER TABLE schools ADD COLUMN county_fips CHAR(5);")
    conn.execute("DELETE FROM schema_version")  # simulate a pre-migrations DB
    conn.commit()

    migrations.ensure_baseline(conn)

    assert migrations.applied_versions(conn) == {0}
    # 001 is still pending — baseline stamps v0 only, it doesn't skip real work
    assert [m.version for m in migrations.pending(conn, migdir)] == [1]


def test_migrate_works_on_a_db_that_has_no_schema_version_table(migdir):
    """The live production DB. It was built before schema_version existed, so
    `migrate` has to create the table itself rather than assuming `init` ran
    first — otherwise the first real migration dies on 'no such table'."""
    old = sqlite3.connect(":memory:")
    try:
        old.execute("CREATE TABLE schools (nces_school_id CHAR(12) PRIMARY KEY)")
        old.commit()
        assert "schema_version" not in migrations._table_names(old)

        write(migdir, "001_add_county.sql", "ALTER TABLE schools ADD COLUMN county_fips CHAR(5);")
        result = migrations.migrate(old, migdir)

        assert result["applied"] == [(1, "add_county")]
        assert "county_fips" in {r[1] for r in old.execute("PRAGMA table_info(schools)")}
    finally:
        old.close()


def test_baseline_is_written_once(conn):
    conn.execute("DELETE FROM schema_version")
    conn.commit()

    assert migrations.ensure_baseline(conn) is True
    assert migrations.ensure_baseline(conn) is False


# ---------------------------------------------------------------- applying


def test_migration_actually_alters_an_existing_table(conn, migdir):
    """The whole point: init_db() cannot do this, a migration must."""
    before = {r[1] for r in conn.execute("PRAGMA table_info(schools)")}
    assert "county_fips" not in before

    write(migdir, "001_add_county.sql", "ALTER TABLE schools ADD COLUMN county_fips CHAR(5);")
    result = migrations.migrate(conn, migdir)

    after = {r[1] for r in conn.execute("PRAGMA table_info(schools)")}
    assert "county_fips" in after
    assert result["applied"] == [(1, "add_county")]


def test_applied_migration_is_not_reapplied(conn, migdir):
    write(migdir, "001_add_county.sql", "ALTER TABLE schools ADD COLUMN county_fips CHAR(5);")
    migrations.migrate(conn, migdir)

    # A second run must be a no-op, not a duplicate-column error.
    assert migrations.migrate(conn, migdir)["applied"] == []


def test_migrations_apply_in_order(conn, migdir):
    write(migdir, "002_add_b.sql", "ALTER TABLE schools ADD COLUMN col_b TEXT;")
    write(migdir, "001_add_a.sql", "ALTER TABLE schools ADD COLUMN col_a TEXT;")

    assert migrations.migrate(conn, migdir)["applied"] == [(1, "add_a"), (2, "add_b")]


def test_failed_migration_rolls_back_and_leaves_version_at_last_good(conn, migdir):
    write(migdir, "001_good.sql", "ALTER TABLE schools ADD COLUMN col_a TEXT;")
    write(migdir, "002_bad.sql", "ALTER TABLE schools ADD COLUMN col_a TEXT;")  # dup

    with pytest.raises(RuntimeError, match="002_bad"):
        migrations.migrate(conn, migdir)

    assert migrations.current_version(conn) == 1
    assert "col_a" in {r[1] for r in conn.execute("PRAGMA table_info(schools)")}


def test_dry_run_reports_without_applying(conn, migdir):
    write(migdir, "001_add_county.sql", "ALTER TABLE schools ADD COLUMN county_fips CHAR(5);")

    result = migrations.migrate(conn, migdir, dry_run=True)

    assert result["pending"] == [(1, "add_county")]
    assert result["applied"] == []
    assert "county_fips" not in {r[1] for r in conn.execute("PRAGMA table_info(schools)")}


def test_current_version_reflects_highest_applied(conn, migdir):
    write(migdir, "001_a.sql", "ALTER TABLE schools ADD COLUMN col_a TEXT;")
    write(migdir, "002_b.sql", "ALTER TABLE schools ADD COLUMN col_b TEXT;")
    migrations.migrate(conn, migdir)

    assert migrations.current_version(conn) == 2


# ---------------------------------------------------------------- drift


def test_no_drift_between_fresh_schema_and_itself(conn):
    """The repo invariant: sql/schema.sqlite.sql builds a DB that matches
    itself. Fails the moment someone edits the schema file mid-change."""
    assert migrations.schema_drift(conn, SCHEMA_PATH.read_text()) == {}


def test_drift_detects_a_column_added_to_the_schema_file_with_no_migration(conn):
    """The exact mistake this guards: schema.sqlite.sql gains a column, fresh
    dev DBs have it, the deployed DB silently does not."""
    schema_plus = SCHEMA_PATH.read_text().replace(
        "    is_magnet        BOOLEAN\n);",
        "    is_magnet        BOOLEAN,\n    county_fips      CHAR(5)\n);",
        1,
    )

    drift = migrations.schema_drift(conn, schema_plus)

    assert "schools" in drift
    assert drift["schools"]["missing"] == {"county_fips"}


def test_drift_reports_an_entirely_missing_table(migdir):
    bare = sqlite3.connect(":memory:")
    try:
        drift = migrations.schema_drift(bare, SCHEMA_PATH.read_text())
        assert "incidents" in drift
        assert drift["incidents"]["missing"] == {"<entire table>"}
    finally:
        bare.close()


def test_real_migrations_directory_is_valid():
    """Catches a badly-named or duplicate-numbered file at commit time rather
    than on a production `migrate` run."""
    migrations.discover_migrations()  # raises if the real dir is malformed


# ------------------------------------------------- fresh vs pre-migration DB

def test_fresh_db_is_stamped_at_head_not_replayed(migdir):
    """The trap: schema.sqlite.sql always builds the CURRENT shape, so a
    brand-new DB already has every column the migrations add. Stamping it at 0
    would make `migrate` replay `ADD COLUMN` against a column that exists and
    abort. Only reproducible once real migrations exist, which is why this
    lands alongside the first three.
    """
    write(migdir, "001_a.sql", "ALTER TABLE t ADD COLUMN c INTEGER;")
    conn = sqlite3.connect(":memory:")
    try:
        # Stands in for schema.sqlite.sql having produced the post-001 shape.
        conn.execute("CREATE TABLE t (id INTEGER, c INTEGER)")
        migrations.stamp_fresh(conn, migdir)

        assert migrations.applied_versions(conn) == {0, 1}
        assert migrations.pending(conn, migdir) == []
        # The real assertion: must not raise "duplicate column name: c".
        migrations.migrate(conn, migdir)
    finally:
        conn.close()


def test_pre_migration_db_still_replays_migrations(migdir):
    """The other half: a DB predating the system must NOT be stamped at head,
    or it would never receive the columns it is missing."""
    write(migdir, "001_a.sql", "ALTER TABLE t ADD COLUMN c INTEGER;")
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE t (id INTEGER)")  # pre-001 shape
        migrations.ensure_baseline(conn)
        assert migrations.applied_versions(conn) == {0}

        migrations.migrate(conn, migdir)
        assert {r[1] for r in conn.execute("PRAGMA table_info(t)")} == {"id", "c"}
    finally:
        conn.close()


def test_has_baseline_tables_distinguishes_new_from_existing():
    fresh = sqlite3.connect(":memory:")
    seeded = sqlite3.connect(":memory:")
    try:
        assert migrations.has_baseline_tables(fresh) is False
        seeded.executescript(SCHEMA_PATH.read_text())
        assert migrations.has_baseline_tables(seeded) is True
    finally:
        fresh.close()
        seeded.close()


def test_real_migrations_reach_a_pre_migration_database():
    """End-to-end against the ACTUAL migration files: a database at the
    pre-1.0.0 shape must end up column-identical to a fresh schema build."""
    old = sqlite3.connect(":memory:")
    try:
        # v0 `scores`/`geo_rankings` — mirrors the deployed production tables.
        old.executescript("""
            CREATE TABLE scores (
                nces_school_id CHAR(12), school_year CHAR(7),
                serious_per_1k REAL, moderate_per_1k REAL, total_incidents INTEGER,
                serious_share REAL, safety_score REAL, transparency_grade CHAR(1),
                scoreable BOOLEAN, flags TEXT, method_version TEXT,
                computed_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (nces_school_id, school_year)
            );
            CREATE TABLE geo_rankings (
                level TEXT NOT NULL, school_year CHAR(7) NOT NULL, state CHAR(2) NOT NULL,
                geo_key TEXT NOT NULL, display_name TEXT NOT NULL,
                n_schools INTEGER NOT NULL, n_scoreable INTEGER NOT NULL,
                avg_serious_per_1k REAL, percentile_rank REAL, rankable BOOLEAN NOT NULL,
                zhvi_latest REAL, zhvi_month TEXT, affordability_percentile REAL,
                method_version TEXT NOT NULL, computed_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (level, school_year, state, geo_key)
            );
            INSERT INTO scores (nces_school_id, school_year, safety_score, transparency_grade)
            VALUES ('010000100001', '2021-22', 80.0, 'A');
        """)
        old.commit()
        migrations.ensure_baseline(old)
        migrations.migrate(old)

        fresh = sqlite3.connect(":memory:")
        try:
            fresh.executescript(SCHEMA_PATH.read_text())
            for table in ("scores", "geo_rankings", "scores_archive"):
                assert (
                    {r[1] for r in old.execute(f"PRAGMA table_info({table})")}
                    == {r[1] for r in fresh.execute(f"PRAGMA table_info({table})")}
                ), table
        finally:
            fresh.close()

        # 001 must carry existing rows across, not merely create the table.
        assert old.execute("SELECT COUNT(*) FROM scores_archive").fetchone()[0] == 1
    finally:
        old.close()


def test_archive_migration_does_not_double_rows_when_rerun():
    """A restored backup can arrive already archived; re-running must be inert."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(SCHEMA_PATH.read_text())
        # schema.sqlite.sql enables foreign_keys, so `scores` needs its parent.
        conn.execute(
            "INSERT INTO schools (nces_school_id, nces_lea_id, name, state) "
            "VALUES ('010000100001', '0100001', 'Test School', 'AL')"
        )
        conn.execute(
            "INSERT INTO scores (nces_school_id, school_year, safety_score) "
            "VALUES ('010000100001', '2021-22', 80.0)"
        )
        conn.commit()
        sql = (migrations.MIGRATIONS_DIR / "001_scores_archive.sql").read_text()
        conn.executescript(sql)
        conn.executescript(sql)
        assert conn.execute("SELECT COUNT(*) FROM scores_archive").fetchone()[0] == 1
    finally:
        conn.close()
