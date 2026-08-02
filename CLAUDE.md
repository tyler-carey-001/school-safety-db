# School Safety DB - Project Notes

## Environment

- **Conda env**: `school-safety-db` (Python 3.12)
- **Activate**: `conda activate school-safety-db`
- **Install**: `pip install -e ".[dev]"` (editable mode, from project root)
- **Project root**: `<repo>/`

## What this is

Turns federal/state school incident data into a per-school safety score for
parents, without penalizing schools that report diligently. Two decisions
drive everything: (1) severity mix (serious/hard-to-hide incidents vs. minor
ones) matters more than raw incident counts, and (2) a school that reports
suspiciously little compared to its peers gets flagged as a likely
non-reporter, not scored as "safe." See `sql/schema.sqlite.sql` and
`school_safety_db/pipeline/crdc_process.py` for the actual logic.

Historical prototype (mock data, Postgres schema, first-draft scoring script)
lives at `<prototype-files>/` — read for context, don't edit.
This project is the real, buildable version of those ideas.

## Data model

- **`schools`** / **`school_years`** — the spine, from NCES CCD (name,
  address, lat/long, enrollment). Everything else joins on `nces_school_id`
  (12-char: 7-char LEAID + 5-char school ID).
- **`incident_categories`** — canonical taxonomy with a `severity_tier`
  (3=serious/hard-to-hide, 2=moderate, 1=minor, 0=discipline action) that WE
  assign, never trusted from the source.
- **`incidents`** — one row per (school, year, source, category) count, with
  `count_status` distinguishing a real zero from suppressed/missing data.
- **`scores`** — batch-computed output the API reads from: `safety_score`
  (0-100), `transparency_grade` (A-F), `scoreable` (false = display
  "insufficient data", never a score), `flags`.
- **`id_crosswalk`** — maps each source's native school ID to `nces_school_id`.
  Trivial for CRDC (its COMBOKEY already *is* the NCES ID); becomes load-bearing
  once a state scraper with genuinely different IDs is added.

## CLI commands

All via `python -m school_safety_db <command>`.

```
init                       Create tables + seed reference data (idempotent)
download-ccd                Print manual download instructions for NCES CCD
load-ccd                    Load CCD directory + membership CSVs -> schools/school_years
  --directory-file PATH
  --membership-file PATH
  --school-year YYYY-YY
process-crdc                CRDC CSVs -> incidents_normalized.csv + scores.csv
  --data-dir PATH            Directory of CRDC public-use module CSVs
  --out PATH                 Output dir (default data/processed)
  --list-columns             MANDATORY first run for a new CRDC year — verify
                              every category matched real columns before
                              trusting scores (column names drift by year)
load-incidents               Load process-crdc's output CSVs into incidents/scores
  --incidents-csv PATH
  --scores-csv PATH
download-zhvi                Download Zillow's City ZHVI CSV (fully scriptable, no manual step)
  --out PATH                  (default data/raw/zhvi/City_zhvi_..._month.csv)
load-zhvi                    Load a downloaded ZHVI CSV into home_values_zhvi
  --csv PATH
load-geocodes                Backfill schools.latitude/longitude from NCES's
                              public geocode service (fully scriptable, no
                              manual step — separate dataset from CCD/CRDC,
                              joins on nces_school_id)
compute-rankings             Batch-compute state/district/city safety leaderboards
                              + the ZHVI affordability cross-reference
  --school-year YYYY-YY
  --min-scoreable N           Minimum scoreable schools for a geo to be
                              `rankable` (default 5 — see sparsity notes below)
generate-static-pages        Render real, crawlable HTML for every school
  --out PATH                  (default frontend/dist/schools — MUST run
                              AFTER `npm run build`, which empties dist/)
generate-geo-pages           Render static city (/cities/{st}/{slug}), state
                              (/states/{st}), states-index and methodology
                              pages
  --out PATH                  (default frontend/dist — same
                              run-AFTER-`npm run build` rule as above)
generate-sitemap             Write sharded sitemap.xml + robots.txt covering
                              every school/city/state page — run LAST, after
                              both page generators
  --out PATH                  (default frontend/dist)
stats                        DB summary counts
serve                        Launch FastAPI web server
  --host / --port / --reload/--no-reload / --workers
```

## Pipeline run order (FK-dependent — must be sequential)

```
init -> download-ccd (manual) + load-ccd -> download-crdc (manual)
     -> process-crdc --list-columns -> [reconcile COLUMN_MAP vs real codebook]
     -> process-crdc -> load-incidents
     -> download-zhvi + load-zhvi -> compute-rankings
     -> load-geocodes
     -> (frontend) npm run build -> generate-static-pages
     -> generate-geo-pages -> generate-sitemap
```

## Map

`frontend/src/components/SchoolMap.jsx` — Leaflet + free OpenStreetMap tiles
(no API key, matches every other data source in this project). Uses
`CircleMarker` (SVG, colored via `scoreColor()`) rather than Leaflet's
default pin `Marker`, which deliberately avoids the well-known
marker-icon-doesn't-bundle-correctly-with-Vite issue entirely. Used on
`SearchPage` (list/map toggle over the current result set) and
`SchoolReportPage` (single marker). The static (JS-free) school pages show a
plain link to OpenStreetMap's own map instead — no interactive map without
JS, but still real location info for a visitor landing there directly.

`react-leaflet` is pinned to `^4.2.1`, not the latest major — v5 requires
React 19 and this project is on React 18. Coordinates come from a NCES
geocode service that's a **separate dataset from CCD/CRDC** (see
`pipeline/geocode.py`) — 98.2% of loaded schools matched at last run
(100,249 / 102,067); the rest have no marker and are silently skipped by
`SchoolMap`, not treated as an error.

Neither CCD nor CRDC has a stable scriptable bulk-download URL — both are
manual `.gov` downloads (files.asp / civilrightsdata.ed.gov are dynamic query
tools, not static file listings). No API key involved for either. Zillow's
ZHVI, by contrast, has a stable direct-download CSV URL (see
`pipeline/zhvi.py`) — `download-zhvi` needs no manual step.

## Crawlability: static HTML per school, not just the SPA

The frontend is a client-rendered React SPA — a crawler/fetcher that doesn't
execute JS sees only `<div id="root"></div>`, no content. Since the whole SEO
strategy is ~100K individually indexable school pages, `pipeline/static_pages.py`
renders each one as a real, self-contained HTML document (title, meta
description, Open Graph tags, JSON-LD `School` structured data, and the full
visible content — score, verdict, incident breakdown — as plain HTML/CSS, no
JS required to read it) directly from `queries.get_school_report()`, the same
function the JSON API uses. `scripts/sync_to_vps.sh` runs `generate-static-pages`
right after `npm run build` (order matters — vite empties `dist/` on every
build) and nginx's `try_files $uri $uri.html $uri/ /index.html` serves the
static file for `/schools/{id}` directly, falling back to the SPA only for a
school not yet (re)generated.

`pipeline/seo_pages.py` extends the same idea past the school pages:
`/cities/{st}/{slug}` (18,771 pages), `/states/{st}` (52), `/states`,
`/methodology`, plus `sitemap.xml` (sharded, ~120K URLs) and `robots.txt` are
now generated static HTML too, via `generate-geo-pages` and `generate-sitemap`.
School pages cross-link into them — an "Other schools in this district" peer
comparison, the school's district rank, and links up to its city/state and the
methodology page — so the ~100K school pages are internally linked rather than
orphaned. Pipeline order gains `generate-geo-pages` then `generate-sitemap`
after `generate-static-pages` (sitemap last, since it enumerates what the two
generators wrote), and `scripts/sync_to_vps.sh` runs all three in that order.
Only the search and guide pages remain SPA-only.

Verify a deploy actually fixed this with a plain fetch (no browser/JS), e.g.
`curl -s https://schoolsafetyindex.com/schools/{id} | grep '<title>'` should
show the real school name, not the generic site title.

`compute-rankings` requires `scores` to already be populated (run after
`load-incidents`); the ZHVI join is optional — city/district/state rankings
still compute without it, just with `zhvi_latest`/`affordability_percentile`
left NULL.

### Geo rankings — city/district name collisions and sparsity

`schools.city` and `schools.district_name` are free text, not normalized
IDs. City names collide heavily across states ("Washington" appears in 19
different states) and casing is inconsistent for the same city within a
state — `rankings.py` groups by `(state, UPPER(TRIM(city)))` or
`(state, nces_lea_id)`, never by name alone. About half of all
`(state, city)` and `(state, district)` groups have ≤2 schools, so a
`rankable` gate (`n_scoreable >= MIN_RANKABLE_SCOREABLE`, default 5) mirrors
the per-school `scoreable` philosophy: never show a ranked score for a geo
without enough sample to trust it.

**Critical**: `scores.safety_score` is a national percentile rank, not a raw
rate — never `AVG(safety_score)` across a group (percentile ranks aren't
additive). `rankings.py` always aggregates the raw `serious_per_1k` rate,
then computes a fresh percentile within each level's own pool. See the
module docstring in `pipeline/rankings.py` for the full rationale, including
the same inversion pitfall for the ZHVI affordability percentile.

## Architecture

- Raw `sqlite3` end-to-end (loader + web API) — no ORM. Deliberate: this
  project has no complex mutable ingestion state (no OCR queue, no dedup
  state machine) like OtherProject does — it's CSV batch loads on a periodic
  cadence, so an ORM would add ceremony without buying anything.
- pydantic-settings for config (`.env`), Typer for the CLI, FastAPI for the
  read-only JSON API. No auth/session layer — this is public data.
- Frontend is a separate Vite + React app (`frontend/`) built to static files
  and served by nginx directly in prod; FastAPI never serves HTML in
  production (a local-dev-only `StaticFiles` mount in `web/api.py` lets
  `serve` alone preview the whole stack without nginx).

### Web API (`school_safety_db/web/api.py`)

- `GET /api/schools/search?q=&state=&limit=` — name/city/district search
- `GET /api/schools/{nces_school_id}` — full report-card payload (school info,
  mix, peer comparison, breakdown rows, trend, verdict, plus `peers` /
  `district_rank` for the district comparison shown on the static pages)
- `GET /api/schools/{nces_school_id}/trend` — score history for that school
- `GET /api/stats` — DB summary counts

### Scoring method (`pipeline/crdc_process.py`, vendored from the prototype)

- Bayesian shrinkage of each school's serious-incident rate toward its
  district's rate (`SHRINKAGE_K = 400` pseudo-enrollment) — small schools
  don't get wrecked by one incident.
- Zero-outlier transparency check: a school with enrollment > 500 reporting
  zero everything while its district's expected rate is > 5 per 1,000 gets
  `transparency_grade='F'` and `scoreable=False` — flagged as a suspected
  non-reporter, not scored as safe.
- `safety_score` is a percentile rank (0-100, higher = safer) of a
  severity-weighted incident rate (serious ×6, moderate ×2, minor ×0.5,
  capped) — computed over whatever pool of schools is loaded at the time, so
  it will shift as more states/years get added. `method_version` is stored
  per row so historical scores stay reproducible if the method changes.

## VPS deployment

**Live at https://schoolsafetyindex.com** (and `www.`).

> **Server-level conventions live on the VPS at `/opt/_platform/README.md`** —
> port registry, isolation model, `new-site.sh`, `audit.sh`. That is the source
> of truth for anything not specific to this project, and it sits outside
> `/opt/<project>` so no rsync can overwrite it. The older multi-site notes in
> OtherProject's `CLAUDE.md` are superseded by it.

Second site on the shared VPS (`<VPS_HOST>`), port 8001. Own `/opt` dir, own
conda env, own systemd unit, own nginx server block. See `vps_todo.md` for this
project's own deployment history.

**Runs as system user `schoolsafety`** (changed 2026-08-02 — it previously ran
as `www-data`, the same user as nginx, which meant an nginx compromise could
write this app's database). The systemd unit is sandboxed: `ProtectSystem=strict`
with `ReadWritePaths=/opt/school-safety-db/data`, so `data/` is the only
writable path.

Permissions that matter here:
- `frontend/dist` **must stay world-readable** (`755` dirs / `644` files) —
  nginx serves those 102k pre-rendered pages off disk as `www-data`. Tightening
  that tree 403s the public site.
- `.env` is `600` and `data/*.db` is `640`, both owned by `schoolsafety`.
  nginx never opens them.

nginx routing: `/etc/nginx/sites-available/00-default` is the server-wide
catch-all and rejects unknown Host headers and bare-IP requests on both :80 and
:443 — this project's block matches only its two exact hostnames. (Before
2026-08-02 there was no `default_server` on 443, so `https://<VPS_HOST>` and
any unknown-Host HTTPS request served *this* site by fallthrough.)

TLS via certbot, cert expires 2026-10-17 (auto-renews via `certbot.timer`).
Domain registered/DNS hosted at Cloudflare, DNS-only mode (not proxied) so
certbot's HTTP-01 challenge reaches the origin directly.

## Testing

```bash
pip install -e ".[dev]"
python -m pytest tests/ -v
```

- `tests/unit/test_crdc_process.py` — column matching, reserve-code cleaning,
  and the non-reporter transparency-grade behavior (the core trust feature)
- `tests/unit/test_loader.py` — CSV -> SQLite upsert correctness, orphan
  school ID skipping
- `tests/web/test_api.py` — FastAPI endpoint behavior, including that a
  non-scoreable school never returns a fabricated `safety_score`

## What's NOT Implemented Yet (by design — see the plan)

- State-level scrapers (FL SESIR, NY VADIR, TX TEA, ...) — `id_crosswalk`'s
  fuzzy-matching path exists in the schema but isn't exercised by anything
  yet, since CRDC's IDs already are NCES IDs.
- Browser extension.
- Payments/subscriptions.
- Multi-year trends — only one CRDC collection year is loaded initially, so
  the trend chart will show a single point until more years are loaded.
- CCD's Membership (enrollment) component has no stable scriptable download
  link (unlike the Directory file, which does — see `ccd.py`), so
  `school_years.enrollment` is currently backfilled entirely from CRDC's own
  `Enrollment.csv` module via `load-incidents`, not from CCD. Fine for V1,
  but if a real CCD membership file is ever obtained, load it first — the
  loader's `COALESCE` logic never overwrites an existing value.

## Known scoring limitation: virtual/online schools

Fully-virtual schools (e.g. "TEXAS VIRTUAL ACADEMY AT HALLSVILLE",
`482217012918`) report zero or near-zero incidents in every category — which
is genuine (no physical campus means no fights/weapons/etc.), not evasive
non-reporting. The zero-outlier transparency check in `crdc_process.py`
can't currently distinguish "large school suspiciously reporting nothing"
from "large virtual school genuinely has nothing to report," so virtual
schools get flagged `transparency_grade='F'` / `scoreable=False` alongside
real suspected non-reporters. A future fix would exclude/flag schools by
`schools.school_type` (CCD's `SCH_TYPE_TEXT`, which does distinguish virtual
schools) before running the zero-outlier check — not done in V1.
