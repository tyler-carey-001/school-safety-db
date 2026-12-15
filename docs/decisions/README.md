# Architecture decision records

Each record describes one decision that shaped this project: the situation at
the time, what was chosen, what it cost, and what was rejected. They are short
on purpose. The longer design notes are in [ARCHITECTURE.md](../ARCHITECTURE.md).

| # | Decision | Status |
|---|---|---|
| [0001](0001-sqlite-over-postgres.md) | SQLite instead of Postgres | Accepted |
| [0002](0002-static-prerendering.md) | Pre-render every content page to static HTML | Accepted |
| [0003](0003-peer-relative-transparency-grading.md) | Grade reporting completeness against national peers | Accepted |
| [0004](0004-versioned-sql-migrations.md) | Numbered, forward-only SQL migrations | Accepted |
| [0005](0005-llm-editorials-verified-against-sql.md) | LLM-drafted editorials, verified against SQL | Accepted |

## Format

Every record has the same sections: Status, Context, Decision, Consequences,
Alternatives considered, and Where to look (the files and tests that implement
or enforce the decision). Dates are the date of the commit that introduced the
decision.

A record is not edited when a decision changes. A new record is added and the
old one is marked as superseded.
