# 0004: Numbered, forward-only SQL migrations

Status: Accepted (2026-08-11)

## Context

`sql/schema.sqlite.sql` defines the whole database. Every statement in it is
`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS` or
`INSERT OR IGNORE`, so `init_db()` can run it safely at any time.

That same property makes the file useless for changing a database that
already exists. Adding a column to a `CREATE TABLE IF NOT EXISTS` statement
does nothing when the table is already there. A developer who edits only the
schema file gets a fresh local database with the new column and a production
database without it, and no error from either.

Method 1.0.0 needed new columns on `scores` and `geo_rankings` in a deployed
database of about 350 MB, so the problem had to be solved before that change.

## Decision

Every schema change after the first deploy takes two edits:

1. Change `sql/schema.sqlite.sql`, which remains the definition of a fresh
   database.
2. Add `sql/migrations/NNN_lower_snake_case.sql`, which brings an existing
   database to the same shape.

`school_safety_db/migrations.py` applies pending migrations in version order.
Each one runs in its own transaction and is recorded in a `schema_version`
table in that same transaction. Two files with the same number are an error.

Three starting states are handled separately. A brand-new database is built
from the schema file and stamped as fully migrated. A database that predates
the migration system is stamped at version 0. Any other database gets the
migrations it has not yet run.

`migrate --check` builds a fresh database from the schema file, compares its
tables and columns with the live database, and exits non-zero if they differ.
The deploy script runs it before restarting the API.

Migrations only go forward. To undo one, restore the copy of the database
file taken before it ran.

## Consequences

Good:

- The mistake of editing only the schema file is caught by a command, not by
  a production error.
- A failed migration rolls back to the last good version.
- The mechanism is one small Python module with no added dependency.

Bad:

- The same change is written twice, in two files, and a person must remember
  both. The drift check finds a miss only when someone runs it.
- The drift check compares table and column names. It does not compare
  column types, constraints or indexes.
- Rolling back means restoring a file, which also discards any data loaded
  since the backup.

## Alternatives considered

- **Alembic.** Not a fit: it is built around SQLAlchemy models, and
  this project has none (see [0001](0001-sqlite-over-postgres.md)).
- **Migrations only, with no schema file.** Rejected because a single file
  showing the current shape of every table is easier to read than a chain of
  `ALTER` statements.
- **Down migrations.** Rejected because restoring the file is simpler, and
  down scripts are rarely exercised until they are needed.

## Where to look

- `school_safety_db/migrations.py`
- `sql/schema.sqlite.sql`, `sql/migrations/` (three migrations so far)
- `school_safety_db/database.py` (`init_db()`), `school_safety_db/cli.py`
  (`migrate` command)
- `tests/unit/test_migrations.py`: ordering, duplicate versions, rollback on
  failure, baseline stamping and drift detection
