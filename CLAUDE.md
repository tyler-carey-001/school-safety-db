# School Safety DB: conventions and commands

Federal school data (CRDC incidents, NCES CCD directory, NCES geocodes, Zillow
ZHVI) → a batch pipeline → SQLite → a read-only FastAPI JSON API and a small
React SPA, plus about 140k pre-rendered static HTML pages served by nginx.
Live at https://schoolsafetyindex.com.

- Design and rationale: `docs/ARCHITECTURE.md` (read the relevant section before
  changing scoring, search, page tiers or editorials)
- Environment, deploy, nginx and permissions: `docs/OPERATIONS.md`
- Open work and known limitations: GitHub issues

## Environment

- **Dev copy** at `/opt/school-safety-db-dev` (`.venv/`, dev DB at
  `data/school_safety.db`). **Prod** at `/opt/school-safety-db`, which only
  `scripts/deploy.sh` writes to.
- Never `pip install -e` the dev tree into the prod conda env.
- Local setup anywhere else: `pip install -e ".[dev]"`, `cp .env.example .env`,
  and `cd frontend && npm ci`.
- Push after every session. GitHub is the offsite copy.

## Commands

```bash
python -m pytest tests/ -q                  # tests (deploy.sh runs these first)
python -m school_safety_db serve --reload   # API on :8000
cd frontend && npm run dev                  # Vite dev server
python -m school_safety_db migrate --check  # schema drift check
python -m school_safety_db stats            # DB summary counts
bash scripts/deploy.sh                      # deploy; success ends with "Deploy complete."
```

For every CLI command: `python -m school_safety_db <cmd> --help`.

### Pipeline order (FK-dependent, run in sequence)

```
init
-> load-ccd                      (CCD is a manual download; see download-ccd)
-> process-crdc --list-columns   (MANDATORY for a new CRDC year: column names drift)
-> process-crdc -> load-incidents
-> compute-scores [--dry-run | --verify]
-> download-zhvi -> load-zhvi -> compute-rankings [--min-scoreable N]
-> load-geocodes
-> (frontend) npm run build
-> generate-static-pages -> generate-geo-pages -> generate-sitemap   (sitemap LAST)
```

Optional: `draft-editorial --dry-run` (needs `pip install -e ".[editorial]"`).

## Rules that are easy to break

1. **Schema changes take two edits.** Change `sql/schema.sqlite.sql` **and**
   add `sql/migrations/NNN_name.sql`. The schema file is all
   `IF NOT EXISTS`, so editing it alone does nothing to an existing DB.
   Migrations only go forward.
2. **Pre-rendered pages win over React.** nginx serves `dist/**.html` before
   the SPA. Every user-visible school-page section must exist in
   `pipeline/static_pages.py` (`test_static_pages.py` enforces this). When a
   route becomes pre-rendered, delete its React route **and** remove it from
   the nginx `@spa` allowlist in the same commit.
3. **nginx:** keep the explicit `location = /`, and never put `$uri/` back
   into `try_files` (each fix breaks the other; see OPERATIONS).
4. **A 200 from `/api/` doesn't prove the route exists.** Unknown paths fall
   through to HTML. Assert the content type or the body.
5. **Never average `safety_score`.** It's a percentile rank. Aggregate the
   raw `serious_per_1k` rate, then re-rank within each pool.
6. **Group geos by ID, not by name.** Use `(state, UPPER(TRIM(city)))` or
   `(state, nces_lea_id)`.
7. **Unscoreable means no score.** When `scoreable = 0`, show "No score / not enough
   data", never a number. `scoreable` requires grade A or B, and a silent
   record is capped at C.
8. **Scoring thresholds are published verbatim on `/methodology`.** Change
   one and bump `METHOD_VERSION` and update that page. Before deploying a
   recompute, all four hard guards in `docs/ARCHITECTURE.md` must return 0.
9. **Peer cohorts are national, not per state, and deterministic.** Sort by
   `(enrollment, school_id)`. `peers.school_level()` (one bucket) and
   `queries.SCHOOL_LEVELS` (multi-membership) stay separate.
10. **Any paged endpoint returns `total`.** Search ranks *before* `LIMIT`, and
    one `_search_where()` feeds the list, the count and the map.
11. **The LLM never supplies facts, and never runs at request time.** Every
    number comes from `state_facts()`, and `verify_draft()` plus
    `audit_draft()` reject anything else. Drafts go to
    `data/editorial_drafts/`; only reviewed files in
    `data/editorial_published/` get rendered.
12. **Don't remove the virtual-school caveat** on D/E pages (#5).
13. **Check a number's basis before adding it to a page.**
    `geo_rankings.n_schools` is the scored set, not all schools.

## Code conventions

- Raw `sqlite3`, no ORM. Use parameterized SQL only. The `nces_school_id`
  key is `CHAR(12)`; never cast it to int.
- Config comes only from `school_safety_db/config.py` (pydantic-settings,
  `.env`). Every setting must appear in `.env.example`.
- The CLI uses Typer (`cli.py`). The API uses FastAPI (`web/api.py`), with
  queries in `web/queries.py` and verdict text in `web/narrative.py`
  (deterministic templates).
- The frontend is Vite + React 18. `react-leaflet` is pinned to v4.
  `SchoolMap` uses canvas `CircleMarker`s.
- `pipeline/static_pages.py` mirrors the design tokens in
  `frontend/src/styles/tokens.js` by hand. Change both together.
- Never commit `data/`, `.env`, host addresses or SSH details.
- Use a branch per change and open a PR. Tests must pass.

## Tests worth knowing

- `test_peers.py`: every grade letter is reachable, no small school is
  accused, results are deterministic, and anti-gaming holds.
- `test_scoring.py`: the v0.2.0 defect locks, inverted by 1.0.0. Don't
  delete them.
- `test_editorial.py`: derived numbers are rejected, and the allowed fact set
  stays at 60 or fewer entries.
- `test_indexing.py`: the noindex predicate agrees between Python and SQL.
- `tests/web/test_api.py`: search `total`, paging without overlap, level
  semantics, and no made-up scores.
