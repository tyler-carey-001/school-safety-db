# 0001: SQLite instead of Postgres

Status: Accepted (2026-07-19)

## Context

The site publishes federal school data that changes rarely. The Civil Rights
Data Collection (CRDC) is released roughly every two years, and the other
sources (the NCES directory, NCES geocodes, Zillow home values) are loaded as
bulk files. Nothing a visitor does writes to the database: there are no
accounts, no comments and no sessions.

All writes come from a batch pipeline that is run by hand, in a fixed order,
on a single server. The resulting database is about 350 MB and covers
102,067 schools.

An earlier prototype of this project used a Postgres schema. That prototype
is kept outside this repository.

## Decision

Use one SQLite file, accessed through Python's standard `sqlite3` module with
hand-written, parameterized SQL. There is no ORM.

`school_safety_db/database.py` is the only place a connection is opened. Every
connection sets `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL` and a
30 second busy timeout. The API opens a new connection for each request and
closes it when the request ends. The API issues only `SELECT` statements.

## Consequences

Good:

- There is no database server to install, secure, monitor or upgrade. The
  API process and the pipeline both read the same file.
- A backup, a rollback point or a development copy is one file, produced with
  SQLite's `.backup` command.
- A reviewer can run the whole project locally without provisioning anything.
- With no ORM, the SQL that runs is the SQL in the source. Scoring and ranking
  queries can be read and checked directly.
- Write-ahead logging lets the API keep reading while the pipeline writes.

Bad:

- SQLite allows one writer at a time. Two pipeline stages cannot write
  concurrently, and a long write holds the lock. This is acceptable only
  because the pipeline is sequential and runs by hand.
- The API's connections are not opened in read-only mode. "Read-only" is a
  property of the queries it runs, not something the connection enforces.
- Foreign keys are enforced, so the pipeline stages must run in dependency
  order (schools before incidents, incidents before scores). The order is
  documented rather than automated.
- `ALTER TABLE` in SQLite is limited, which shapes how migrations are written
  (see [0004](0004-versioned-sql-migrations.md)).
- Search uses `LIKE` scans, which cost roughly 65 to 95 ms per query. The
  next step, if needed, would be SQLite's FTS5 extension.
- The design does not scale horizontally. A second server would need its own
  copy of the file.

## Alternatives considered

- **Postgres.** Better concurrency, richer types and full-text search. It was
  rejected because none of those address a problem this project has, and it
  would add a service to operate for a dataset that is rebuilt in batches and
  read by one small API.
- **An ORM (SQLAlchemy) over either database.** Rejected because the project
  has no complex mutable state to model. The work is bulk loads and analytic
  queries, where an ORM adds a layer without removing any SQL.

## Where to look

- `school_safety_db/database.py`: connection setup and `init_db()`
- `sql/schema.sqlite.sql`: the full schema
- `school_safety_db/web/api.py` and `web/queries.py`: the read path
- `tests/unit/test_loader.py`: upsert behavior and skipping of orphan school IDs
- `tests/web/test_api.py`: API behavior
