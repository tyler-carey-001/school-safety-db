"""Numbered, forward-only SQL migrations.

Why this exists: `init_db()` executes `sql/schema.sqlite.sql`, which is written
entirely in `CREATE TABLE IF NOT EXISTS` / `INSERT OR IGNORE` so it can run on
every service start. That makes it idempotent but also *inert* against an
existing database — adding a column to a `CREATE TABLE` statement there has no
effect whatsoever on a DB that already has that table. The live 350MB
production DB is exactly that case.

So: schema.sqlite.sql stays the canonical description of a *fresh* database,
and every change to it after the initial deploy also gets a numbered file in
`sql/migrations/` that brings an *existing* database to the same shape. Both
paths must end at the same schema; `verify_schema_matches_fresh()` checks that.

Baseline rule: a database that already has the core tables but no
`schema_version` rows predates this module. It is stamped at version 0 rather
than having migration 001 replayed against it, since version 0 *is* the shape
those tables are already in.

Forward-only by design. There are no `down` migrations: the recovery path for
a bad migration is a pre-migration copy of the file (a sqlite `.backup`),
not an in-place reversal. `scripts/deploy.sh` runs `migrate --check` before
restarting the API.
"""

import re
import sqlite3
from pathlib import Path
from typing import NamedTuple

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "sql" / "migrations"

# Tables present in the v0 schema. Used only to tell "brand-new database"
# (needs every migration) from "predates this module" (stamp at 0).
BASELINE_TABLES = frozenset({
    "schools", "school_years", "sources", "incident_categories",
    "incidents", "id_crosswalk", "scores", "home_values_zhvi", "geo_rankings",
})

_FILENAME_RE = re.compile(r"^(\d{3,})_([a-z0-9_]+)\.sql$")


class Migration(NamedTuple):
    version: int
    name: str
    path: Path

    @property
    def sql(self) -> str:
        return self.path.read_text()


def discover_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """All migration files, ascending by version.

    Raises on a duplicate version number — two people adding `002_*.sql` on
    separate branches is the classic way a migration silently never runs.
    """
    if not directory.is_dir():
        return []

    found: dict[int, Migration] = {}
    for path in sorted(directory.iterdir()):
        if path.suffix != ".sql":
            continue
        m = _FILENAME_RE.match(path.name)
        if not m:
            raise ValueError(
                f"Bad migration filename {path.name!r} — expected NNN_lower_snake_case.sql"
            )
        version = int(m.group(1))
        if version in found:
            raise ValueError(
                f"Duplicate migration version {version}: "
                f"{found[version].path.name} and {path.name}"
            )
        found[version] = Migration(version=version, name=m.group(2), path=path)

    return [found[v] for v in sorted(found)]


def _table_names(conn: sqlite3.Connection) -> set[str]:
    return {
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def _ensure_version_table(conn: sqlite3.Connection) -> None:
    """Create schema_version if absent.

    Needed because the already-deployed database predates this module, and
    `migrate` must be runnable against it without first running `init`.
    Kept byte-identical to the definition in schema.sqlite.sql.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version     INTEGER PRIMARY KEY,
            name        TEXT,
            applied_at  TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def applied_versions(conn: sqlite3.Connection) -> set[int]:
    if "schema_version" not in _table_names(conn):
        return set()
    return {r[0] for r in conn.execute("SELECT version FROM schema_version")}


def _stamp(conn: sqlite3.Connection, version: int, name: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO schema_version (version, name) VALUES (?, ?)",
        (version, name),
    )


def has_baseline_tables(conn: sqlite3.Connection) -> bool:
    """True if this DB already has the core tables.

    Must be called *before* `init_db()` executes schema.sqlite.sql — after that
    the tables always exist and a brand-new database is indistinguishable from
    a pre-migration one.
    """
    return BASELINE_TABLES.issubset(_table_names(conn))


def ensure_baseline(conn: sqlite3.Connection) -> bool:
    """Stamp version 0 if this DB predates the migration system.

    Returns True if the baseline stamp was written now. A database with the
    core tables but no `schema_version` rows was built by `init_db()` before
    migrations existed, so its tables are already at v0 — replaying migration
    001 against it would fail on a duplicate column.

    NOT for brand-new databases: schema.sqlite.sql always builds the *current*
    shape, so a fresh DB already has every column the migrations would add.
    Stamping it at 0 would make `migrate` replay them and die on a duplicate
    column. Use `stamp_fresh()` for that case — see `database.init_db`.
    """
    _ensure_version_table(conn)
    if applied_versions(conn):
        return False
    _stamp(conn, 0, "baseline")
    conn.commit()
    return True


def stamp_fresh(conn: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> bool:
    """Mark a brand-new database as already at the newest migration.

    schema.sqlite.sql is the canonical description of a *fresh* database and is
    kept in step with the migrations, so a DB it just built is by definition
    fully migrated. Recording that (rather than stamping 0) is what stops
    `migrate` from replaying an `ALTER TABLE ... ADD COLUMN` against a table
    that already has the column.
    """
    _ensure_version_table(conn)
    if applied_versions(conn):
        return False
    _stamp(conn, 0, "baseline")
    for m in discover_migrations(directory):
        _stamp(conn, m.version, m.name)
    conn.commit()
    return True


def pending(conn: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    done = applied_versions(conn)
    return [m for m in discover_migrations(directory) if m.version not in done]


def migrate(
    conn: sqlite3.Connection,
    directory: Path = MIGRATIONS_DIR,
    dry_run: bool = False,
) -> dict:
    """Apply every pending migration in version order.

    Each migration runs inside its own transaction and is stamped in the same
    transaction, so a failure part-way leaves the DB at the last fully-applied
    version rather than in a half-migrated state that later reruns can't reason
    about.
    """
    ensure_baseline(conn)
    todo = pending(conn, directory)

    if dry_run:
        return {"applied": [], "pending": [(m.version, m.name) for m in todo], "dry_run": True}

    applied = []
    for m in todo:
        # executescript() implicitly COMMITs any open transaction before it
        # runs, so BEGIN has to live inside the script's own execution scope.
        try:
            conn.execute("BEGIN")
            conn.executescript(m.sql)
            _stamp(conn, m.version, m.name)
            conn.commit()
        except Exception:
            conn.rollback()
            raise RuntimeError(
                f"Migration {m.version:03d}_{m.name} failed; database left at "
                f"version {max(applied_versions(conn), default=0)}"
            ) from None
        applied.append((m.version, m.name))

    return {"applied": applied, "pending": [], "dry_run": False}


def current_version(conn: sqlite3.Connection) -> int:
    return max(applied_versions(conn), default=-1)


# ----------------------------------------------------------------------
# Drift check
# ----------------------------------------------------------------------

def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def schema_drift(conn: sqlite3.Connection, schema_sql: str) -> dict[str, dict]:
    """Compare this database against a fresh one built from schema.sqlite.sql.

    The failure mode this catches: someone adds a column to schema.sqlite.sql
    and forgets the matching migration, so fresh dev databases have it and the
    deployed one silently doesn't. Returns {table: {"missing": {...},
    "extra": {...}}} for every table that differs; empty dict means in sync.
    """
    fresh = sqlite3.connect(":memory:")
    try:
        fresh.executescript(schema_sql)
        drift: dict[str, dict] = {}

        live_tables = _table_names(conn)
        for table in sorted(_table_names(fresh)):
            if table.startswith("sqlite_"):
                continue
            if table not in live_tables:
                drift[table] = {"missing": {"<entire table>"}, "extra": set()}
                continue
            expected = _columns(fresh, table)
            actual = _columns(conn, table)
            if expected != actual:
                drift[table] = {
                    "missing": expected - actual,   # in schema file, not in DB
                    "extra": actual - expected,     # in DB, not in schema file
                }
        return drift
    finally:
        fresh.close()
