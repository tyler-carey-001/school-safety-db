# School Safety DB - Project Notes

## Environment — VPS-primary development (as of 2026-08-02)

**The VPS is the primary dev machine.** The Mac (old project root
`<repo>/`) is retired to "just a
keyboard" — don't develop there, and never run its old `sync_to_vps.sh`
again (superseded by `scripts/deploy.sh`; kept only for history).

- **Dev copy**: `/opt/school-safety-db-dev` — git clone of
  `github.com/tyler-carey-001/school-safety-db` (private; auth via the
  `~/.ssh/github_deploy` key, write access enabled)
- **Dev python**: `.venv/` inside the dev copy (Python 3.12, created from the
  conda interpreter, `pip install -e ".[dev]"`). Never `pip install -e` the
  dev tree into the prod conda env `school-safety-db` — that would flip the
  live service to importing dev code.
- **Dev DB**: `data/school_safety.db` inside the dev copy (sqlite `.backup`
  of prod; can be rebuilt from scratch from `/opt/data-raw` CSVs to exercise
  the loaders)
- **Prod**: `/opt/school-safety-db` — conda env `school-safety-db`, systemd
  unit, nginx. Only `scripts/deploy.sh` should write here.
- **Deploy**: `bash scripts/deploy.sh` (run as root from anywhere) — tests →
  vite build → sync code+SPA to prod → **restart API + health checks** →
  regenerate all static pages against prod DB. ~2-8 min end-to-end, site stays
  up. A successful run ends with `Deploy complete.` — **treat its absence as a
  failed deploy**, and don't judge it by exit code if you piped the script
  through `tee` (the pipeline reports `tee`'s status, not the script's).
- **Restart comes before page regeneration, deliberately** (reordered
  2026-08-11). The sync step puts the new SPA bundle live the moment it lands —
  nginx serves it off disk, no restart involved — while the API keeps running
  old code until the restart. With the ~7-minute regeneration in between, that
  mismatch stayed open the whole time, and a deploy killed during it stranded
  prod there: the new frontend called an endpoint the old API didn't have and
  got nginx's SPA HTML fallback instead of JSON. Page generation doesn't touch
  the API process, so it belongs last, where an interrupted run is harmless
  (pages are overwritten in place with content already being served).
- **A 200 from an `/api/` path is not proof the route exists** — unknown paths
  fall through to the SPA fallback and return HTML with a 200. When checking a
  new endpoint, assert the content type or parse the body; deploy.sh now
  asserts `application/json` on `/api/schools/search/map` for exactly this
  reason.
- **Health checks must not pipe `curl` into `grep -q`** (fixed 2026-08-11).
  `grep -q` exits on first match, SIGPIPEs `curl` mid-write (exit 23), and
  `set -o pipefail` then aborts the script — so a completely successful deploy
  reported failure, nondeterministically (4 runs in 5). Capture into a variable
  first, then `grep -q <<<"$var"`, so each command's status is judged alone.
- **Node**: v18 via apt on the VPS (vite 5.4 supports it). Peak build RSS
  ~333 MB — fine on this 1.9 GB box.
- **Push after every session**: `git push` — GitHub is the offsite copy; the
  VPS is otherwise the only machine with this code.

## What this is

Turns federal/state school incident data into a per-school safety score for
parents, without penalizing schools that report diligently. Two decisions
drive everything: (1) severity mix (serious/hard-to-hide incidents vs. minor
ones) matters more than raw incident counts, and (2) a school that reports
suspiciously little compared to its peers gets flagged as a likely
non-reporter, not scored as "safe." See `sql/schema.sqlite.sql`,
`school_safety_db/pipeline/scoring.py` and `pipeline/peers.py` for the actual
logic. (`crdc_process.py` is a pure CSV parser as of METHOD_VERSION 1.0.0 — its
scorer was deleted, not refactored; see below.)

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
  (0-100), `transparency_grade` (A-F, **all six reachable** as of METHOD_VERSION
  1.0.0), `scoreable` (false = display "insufficient data", never a score),
  `flags`, plus the peer-comparison inputs behind the grade
  (`peer_reference_rate`, `expected_incidents`, `reported_ratio`,
  `categories_reported`, `peer_cohort`). Pre-1.0.0 rows are kept in
  `scores_archive` as the rollback and grade-diff source.
- **`id_crosswalk`** — maps each source's native school ID to `nces_school_id`.
  Trivial for CRDC (its COMBOKEY already *is* the NCES ID); becomes load-bearing
  once a state scraper with genuinely different IDs is added.

## CLI commands

All via `python -m school_safety_db <command>`.

```
init                       Create tables + seed reference data + run migrations (idempotent)
migrate                     Apply pending schema migrations from sql/migrations/
  --dry-run                  List pending migrations without applying
  --check                    Also diff this DB vs a fresh schema.sqlite.sql build; exit 1 on drift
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
compute-scores               Recompute scores from the DATABASE (not the CRDC CSVs)
  --school-year YYYY-YY
  --dry-run                  Compute and report without writing
  --verify                   Diff against stored scores, per field; exit 1 on a
                              mismatch in the exact fields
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
     -> compute-scores            # optional today; the authoritative path from Phase 3
     -> download-zhvi + load-zhvi -> compute-rankings
     -> load-geocodes
     -> (frontend) npm run build -> generate-static-pages
     -> generate-geo-pages -> generate-sitemap
```

## Schema changes go through migrations, not schema.sqlite.sql alone

`init_db()` executes `sql/schema.sqlite.sql`, which is written entirely in
`CREATE TABLE IF NOT EXISTS` so it can run on every service start. That makes
it idempotent and also **inert against an existing database**: adding a column
to a `CREATE TABLE` there has no effect whatsoever on a DB that already has
that table — which includes the deployed 350MB one. Editing only the schema
file is therefore a silent no-op in production, and the classic way this bites
is that fresh dev databases have the new column and prod doesn't.

So every post-deploy schema change is *two* edits: `sql/schema.sqlite.sql` (the
canonical shape of a fresh DB) **and** a numbered `sql/migrations/NNN_name.sql`
(bringing an existing DB to the same shape). `migrate --check` diffs a live DB
against a fresh build of the schema file and exits non-zero on drift — run it
before a deploy. See `school_safety_db/migrations.py`. Forward-only by design:
the rollback path is the pre-migration DB file, since `sync_to_vps.sh` already
stops the service and rsyncs the DB wholesale.

## Scoring reads the database, not the CRDC CSVs

`compute_scores` used to live in `crdc_process.py`, so changing a formula meant
re-parsing 800MB of CRDC CSVs. It now lives in `pipeline/scoring.py` and reads
`incidents ⋈ schools ⋈ school_years` — a ~4-second job. That also lets scoring
see columns CRDC doesn't ship (county FIPS, locale, virtual flags), which the
v2 method needs.

The port is behaviorally verbatim for METHOD_VERSION 0.2.0, and deliberately
so: v2's diffs should be attributable to the new method, not the move. Two
things verify that — `tests/unit/test_scoring.py::
test_db_scorer_matches_legacy_scorer_field_for_field` drives both scorers from
one fixture and requires identical output, and `compute-scores --verify` diffs
against the stored table.

**Expect `--verify` to report differences on the real DB, and know why.**
`loader.load_incidents` drops 2,756 schools CRDC covers that aren't in our CCD
load, so this path scores 95,254 where the CSV path scored 98,011. A smaller
pool moves the `safety_score` percentile (mean 0.18, p99 0.5) and changes the
*district aggregates* — `d_rate` and `exp_all` — for the 619 districts that
lost a member. Restricting the comparison to the 86,484 schools in unaffected
districts gives **exactly zero** mismatches on `serious_per_1k`,
`transparency_grade`, and `scoreable`. That is the evidence the port is clean;
it is a pool artifact, not a method change.

`process-crdc` still emits scores.csv even though `compute-scores` supersedes
its scoring content, because `loader.load_scores` is currently the only thing
that populates `school_years.enrollment` (from CRDC's Enrollment module).
Dropping scores.csv before enrollment has its own load path would leave
scoring with nothing to divide by.

## Map

`frontend/src/components/SchoolMap.jsx` — Leaflet + free OpenStreetMap tiles
(no API key, matches every other data source in this project). Uses
`CircleMarker` (SVG, colored via `scoreColor()`) rather than Leaflet's
default pin `Marker`, which deliberately avoids the well-known
marker-icon-doesn't-bundle-correctly-with-Vite issue entirely. Used on
`SearchPage` (list/map toggle; the map plots **all** matches via
`/api/schools/search/map`, capped at 1,000 — see "Map view plots every match")
and `SchoolReportPage` (single marker) — but **`SchoolReportPage.jsx` (the React
version) is unreachable in production for any school that has a static page**,
i.e. all of them: nginx's `try_files $uri $uri.html ...` serves
`frontend/dist/schools/{id}.html` directly and the SPA never loads for that
route. This bit us once already — the map was added to the React component
first, deployed, and was invisible on the live site because the static page
(built earlier for crawlability) took precedence and had no map at all.
**Any future feature added to `SchoolReportPage.jsx` needs the equivalent
built into `pipeline/static_pages.py` too, or it will silently never be seen
in production.** This is now enforced rather than remembered:
`tests/unit/test_static_pages.py` greps both files for every user-visible
section and fails if either lacks one. An intentional divergence has to be
declared in `KNOWN_DIVERGENCES` with a written reason — and a second test
fails once a declared divergence is resolved, so the allowlist can't rot into
stale excuses. It already documents one real gap: the **Trend** card is
React-only (only one CRDC year is loaded, so the chart is a single point), and
is therefore invisible on every production page today. The static pages now embed their own map as a progressive
enhancement — vanilla Leaflet loaded from a CDN (unpkg, no SRI hash since we
can't safely hand-verify one — see code comment), rendered into a
`#school-map` div via an inline `<script>`. Core content (the "Open in
OpenStreetMap" link) still works with JS off; the embedded map is JS-only
on top of that, never a requirement for the real content to be readable.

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

## Scoring method 1.0.0 — the peer cohort

`pipeline/peers.py` holds it. Each school is compared to the ~1,500 schools
nearest it in enrollment that teach the same grade levels, **nationally**;
within that group, only schools that reported *something* count, and the bar is
the **25th percentile** of their incident rate — a low-reporting peer, not a
typical one. `expected = bar x enrollment / 1000`. Reporting under a quarter of
that caps the grade at C; 3+ incidents short is D, 10+ short is E.

Things that will look wrong later and are deliberate:

- **The cohort is not conditioned on state.** Share of schools reporting
  nothing: GA 13.1%, NC 13.3%, NY 48.3%, TX 56.6%, ME 71.8%, PR 96.2%. A
  state-relative baseline declares Puerto Rico's 96% silence normal *for Puerto
  Rico* and restores every A. A state effect here is a reporting effect.
- **Framed as evidentiary strength, not accusation.** "Is this school lying?"
  is unprovable per-school and a liability to publish; "does this record
  support a claim of safety?" is provable. So a silent record can never be an
  A, but a small school is never accused — at small enrollments a genuine zero
  is common.
- **Schools whose `grade_high` doesn't resolve (UG/AE/M/NULL) get no peer group
  and therefore no D/E.** An earlier draft pooled them into one `other` cohort,
  which produced a flat 34/1,000 reference rate and handed a D to twelve
  90-150-student adult transition and vocational programs.
- **A silent record is capped at C even when the test can't run.** Without
  that, ~2,400 untestable schools kept an A on a technicality.
- **`school_level()` here is single-bucket and deliberately unlike
  `queries.SCHOOL_LEVELS`**, which is multi-membership ("serves this level")
  for the search filter. A school needs exactly one comparison cohort. Do not
  merge them.
- **`scoreable` requires grade A or B.** A silent record has w≈0 and would
  otherwise rank among the safest schools in the country. Cost: ~42% of schools
  show no score. Admitting C would put 23,861 schools that reported nothing
  back in the top decile — the original defect in a new letter.
- **`safety_score` ranks within the scoreable pool only.** v0.2.0 ranked all
  95,254 then NULLed the unscoreable, leaving ~17% tied at w=0 and a ceiling of
  91.4 instead of 100.
- **Determinism**: `peer_reference_rates` sorts by `(enrollment, school_id)`,
  never enrollment alone. Ties are common, pages regenerate every deploy, and a
  grade that flips between deploys reads as churn.

Thresholds were fit on 2021-22 and are **published verbatim on /methodology** —
change one here and that page becomes a lie. `scores` stores
`peer_reference_rate`/`expected_incidents`/`reported_ratio` per row so a future
year is diffable rather than silently re-baselined.

Hard guards, all of which must return 0 before any recompute is deployed:
no school under 150 students graded D or E; no E under 300; no scoreable
grade-A school with zero incidents; no scoreable school flagged
`silent_record`.

Known-unfixed and stated publicly on `/limitations`: the bar is built from
self-reported data, so it is biased low and **under-flags on purpose**; and
fully-virtual schools have no campus, so a zero is genuine — NCES ships no
virtual flag (`school_type` has only four values), so they are matched by name
and D/E pages carry an explicit caveat.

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

## nginx: two rules that broke the site when changed

Both learned the hard way on 2026-08-12; the deploy now asserts against both.

**`location = /` must be explicit.** `try_files $uri $uri.html @spa` has no
directory-index step, so "/" matches nothing, falls through to `@spa`, fails its
allowlist, and **serves the 404 page with a 404 status.** The homepage was down
until an explicit `location = / { try_files /index.html =404; }` was added. Every
pre-existing health check passed throughout — they asserted that junk 404s, never
that real pages 200.

**Do NOT put `$uri/` back in `try_files`.** It matched the generated directories
(`districts/`, `cities/`, `schools/`), so `/districts` 301'd to `/districts/` and
then **403'd** because autoindex is off. The fix for a bare collection path is a
generated index page (`districts.html`, `cities.html`), not a directory match.

Those two interact: the obvious fix for each is the other's bug. Keep the
explicit root location and no `$uri/`.

**When a route becomes pre-rendered, take it out of the `@spa` allowlist** —
`rankings` and `guide` both did. Only `/schools/{id}` still legitimately falls
back. A pre-rendered route left in the list means an unknown child path serves
the shell, which since the homepage injection means it serves the **homepage's
body** — how `/guide/affordable-safe-schools` came to dead-end on the homepage.

## Page tiers (what is pre-rendered vs SPA)

| URL | Pages | Source |
|---|---|---|
| `/` | 1 | SPA shell with **prerendered content injected into `#root`** |
| `/schools/{id}` | 102,067 | `pipeline/static_pages.py` |
| `/cities/{st}/{slug}` | 18,771 | `pipeline/seo_pages.py` |
| `/districts/{st}/{slug}` | 18,539 | `pipeline/seo_pages.py` |
| `/states/{st}`, `/states` | 57 + 1 | `pipeline/seo_pages.py` |
| `/rankings`, `/rankings/{level}[/{st}]` | 118 | `pipeline/seo_pages.py` |
| `/methodology`, `/limitations`, `/404` | 3 | `pipeline/seo_pages.py` |
| `/guide/affordable-safe-schools` | — | **SPA-only** |

**Only `/` and `/guide/*` are client-rendered.** `App.jsx` has no `/rankings`
route on purpose — `RankingsPage.jsx` was deleted when the tier was
pre-rendered, because nginx `try_files $uri $uri.html` serves the static file
and a client route would be dead code that never renders in production. That is
the same failure as the school-page map bug (see "Crawlability"), so the rule
is: **when a route becomes pre-rendered, delete its React route in the same
commit.**

The nginx `@spa` allowlist must track this. It lists only routes that legitimately
fall through to the shell (`schools`, `guide`). A pre-rendered route left in that
list means an unknown child path (`/rankings/xyz`) serves a shell with no route to
render it — a 200 with a blank body, i.e. the soft-404 the split was built to kill.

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

- `GET /api/schools/search?q=&state=&limit=&offset=&level=&sort=` —
  name/city/district/state search. Returns `{results, total, limit, offset,
  has_more}` — **`total` is the full match count ignoring the page**, see below
  for why that matters. `level` is elementary/middle/high, `sort` is
  relevance (default) / safest / least_safe / name; unknown values of either
  degrade to unfiltered/relevance rather than 422ing, so a stale bookmarked
  URL still returns results
- `GET /api/schools/search/map?q=&state=&level=` — *all* matches with
  coordinates for the map view, five fields per school instead of eleven.
  Returns `{markers, total, plotted, truncated}`
- `GET /api/schools/{nces_school_id}` — full report-card payload (school info,
  mix, peer comparison, breakdown rows, trend, verdict, plus `peers` /
  `district_rank` for the district comparison shown on the static pages)
- `GET /api/schools/{nces_school_id}/trend` — score history for that school
- `GET /api/stats` — DB summary counts

### Search: a truncated list must never look like a complete one

Fixed 2026-08-11 after a real school (`320048000367` SILVER LAKE ELEMENTARY,
Washoe County SD, Reno NV) appeared to be missing from the site. It wasn't —
it was fully scored with a working static page. Three compounding defects in
`queries.search_schools`, all worth not reintroducing:

1. **The page cap was invisible.** The endpoint returned a bare list, so 25 of
   119 Washoe County matches was indistinguishable from "there are only 25."
   Combined with #2, the school you wanted was simply unreachable and the site
   read as "not in the database." Any paged endpoint added later must return a
   `total` for the same reason.
2. **Ordering was alphabetical, applied before the LIMIT** — so relevance played
   no part in what survived truncation, and a district-name query degenerated
   into "the first 25 schools alphabetically." Now ranked (exact name → name
   prefix → name substring → all terms in name → district/city match) *before*
   LIMIT, tie-broken on `(name, nces_school_id)` so pages never overlap.
3. **The whole query was one substring matched against each column separately**,
   so any name+city or name+state phrasing matched nothing: `silver lake
   elementary reno` returned zero rows. Now tokenized — each term must match
   *something* (OR across columns), terms ANDed together.

State names and codes resolve as terms (`nevada`, `nv`), including multi-word
ones (`new mexico`, `district of columbia`) via greedy adjacent-token joining
in `_search_terms`. A token that is both a real word and a state code (`in`,
`or`, `la`) can only widen a result set, never drop a school — the state
condition is OR'd into that term's column conditions, never AND'd.

`STATE_NAMES`/`state_name` live in `school_safety_db/states.py`, **not** in
`pipeline/static_pages.py` where they started: `static_pages` imports
`web.queries`, so `web.queries` importing `static_pages` for the search state
map would cycle. `static_pages` re-exports both names, so `seo_pages`'s
`from ...static_pages import state_name` still works.

Cost: search is ~65-95ms over 102K schools (two LIKE scans — one COUNT, one
page). If that becomes a problem, FTS5 over `name || district_name || city` is
the next step, not narrowing what gets matched.

One `_search_where()` builds the WHERE for the list, the count **and** the map.
Keep it that way — three hand-maintained copies is how a filter ends up applied
to the list but not the map, leaving the two views quietly disagreeing.

### Grade-level filter: "serves this level", not one bucket per school

`SCHOOL_LEVELS` in `queries.py` matches schools that *serve* the level, so a
K-12 appears under elementary, middle and high, and a 05-08 school appears
under elementary because it genuinely teaches grade 5. Bucketing each school
into exactly one level instead would hide every K-8 from both the elementary
and the middle filter — the common case, not an edge case.

Grade codes come from CCD as text (`PK`, `KG`, `01`..`13`, plus `AE`, `UG`,
`M`, `N`). `_GRADE_ORD` maps PK/N below KG and casts the numerics; AE/UG/M fall
through to NULL on purpose, so the ~1,950 schools with no meaningful grade span
are excluded by a level filter rather than guessed into one.

Sorting by safety puts unscored and non-scoreable schools last in **both**
directions (`_UNSCORED_LAST`). "Least safe first" opening with a wall of
schools that have no score would read as an accusation the data doesn't
support — the same trust rule as never showing a score for `scoreable=0`.

### Map view plots every match, not the current page

The list is paged (50/request); the map is not. `SearchPage` fetches markers
from `/api/schools/search/map` separately for that reason — reusing the list's
rows plotted 50 pins under a header claiming hundreds of matches.

`MAP_MARKER_CAP = 1000` covers the largest district in the data (Puerto Rico
DOE, 853) and the largest city (Houston, 798) in full, so every realistic text
search maps completely. Only a bare state browse exceeds it — CA alone is
10,432 schools / ~1.2 MB. The UI reports `plotted` vs `total` and distinguishes
the two reasons they differ (hit the cap, or no coordinates on file — ~1.8% of
schools aren't geocoded), rather than silently dropping pins.

`SchoolMap` uses Leaflet's **canvas** renderer (`preferCanvas`). The default
SVG renderer creates a DOM node per marker and is visibly slow to pan/zoom at
~850 markers, which is now a routine result size rather than an outlier.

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

## Publishing editorials: two traps

`seo_pages.load_editorials()` reads `data/editorial_published/`, deliberately
separate from the drafts directory so page generation can never pick up
unreviewed model output. Publishing is per-state and reversible — delete a file,
regenerate, and that page is back to tables only.

**`EDITORIAL_DIR` is CWD-relative and generation runs in PROD.** The first
publish silently regenerated all 57 state pages *without* their editorials
because the promoted directory only existed in the dev tree. `deploy.sh` now
rsyncs `data/editorial_published/` (and only that — never the drafts).

**Publishing surfaced a contradiction on 52 of 57 state pages.** The chip read
"732 SCHOOLS" while the editorial prose said 769: `geo_rankings.n_schools`
counts schools with a scores row, not every public school in the state. Same
root confusion as the Clark County scored-set error, but visible as two numbers
disagreeing on one page. `render_state_page` now takes the true count. If you
add a number to a state page, check which basis it uses.

## Editorial drafts are LLM-written, SQL-grounded, and human-reviewed

`pipeline/editorial.py` + `draft-editorial` draft the per-state editorial
intros with Claude. The architecture exists because of one risk: this site's
entire value proposition is that nothing is guessed, and a model writing 51
pages of prose about school safety will eventually invent a number. One
fabricated incident count costs more than all 51 pages are worth, and it is
exactly the kind of error nobody notices until a district or a reporter does.

So the model is **not trusted with facts**:

1. `state_facts()` computes every number in SQL. Deterministic, no model.
2. The model receives those facts and writes only prose — framing, ordering,
   emphasis — and is told it may not introduce a number.
3. **`verify_draft()` checks every number and district name in the output
   against the fact set.** This is the enforcement; the prompt is only the
   request. A failing draft is written with a `.REJECTED` suffix and a header
   naming the unbacked figures.
4. Output goes to `data/editorial_drafts/`, never to `frontend/dist`.
   Publishing unreviewed model text would contradict `/limitations`.

Things that will look over-engineered and are not:

- **The fact set is deliberately small.** A model given twenty numbers finds a
  relationship between two of them and states it as a finding.
  `test_allowed_numbers_stays_small` fails if the allowed set grows past 60
  entries — widen it enough and verification becomes theatre.
- **Derived numbers are rejected even when arithmetically correct.**
  `n_schools - n_scored` is a true statement we never computed, so it isn't in
  the fact set and can't appear. That's the subtle failure the verifier exists
  for, and it has its own test.
- **District names are verified separately.** A model is likelier to smooth
  "Washoe County SD" into "Reno Unified School District" than to invent a
  count, and that error doesn't look like a number.
- **The system prompt forbids calling any school or district dangerous.** The
  data measures *reporting*, not safety. Two tests assert those rules survive
  prompt edits.

**Run `draft-editorial --dry-run` first.** It builds every state's facts and
prompt, reports them, and makes no API call — so a state whose data is
degenerate is found before 40 calls into a 57-state run. That is not
hypothetical: the first dry run found five jurisdictions (AS, BI, GU, MP, VI)
with **zero** scoreable schools and zero rankable districts. Asking a model
"which districts here are safest" when the true answer is "none can be scored"
is a prompt with nothing true to fill it — the most reliable way to induce a
fabricated number. Those five now take a **deterministic templated paragraph
with no model call at all** (`has_nothing_to_say` / `render_no_data_editorial`),
which also means they can be regenerated with no credentials. There is no prose
value a model could add there anyway: the honest version is the same three
paragraphs every time.

**Two backends.** `--backend cli` (default) shells out to the local `claude`
login, so no API key is needed — same pattern as OtherProject's
`AI_BACKEND=claude`. `--backend api` uses the SDK. Two things the CLI backend
must do, both verified rather than assumed: run in an **empty temp directory**
(`claude -p` reads CLAUDE.md from its cwd — from the project root it silently
prepends ~600 lines of pipeline internals to every prompt), and **disable every
tool** (a prose task; a model with WebSearch may go looking for corroboration
and find numbers outside the fact set). Cost: the CLI carries Claude Code's own
system prompt and tool schemas, measured ~17K context tokens per call even from
a clean directory. CLI is convenient, SDK is cheap; both share the checks.

**Three defects surfaced in the first full 57-state run, each found by a
different mechanism.** Worth recording, because they shaped the tooling:

1. **A fabricated derived number — caught by `verify_draft`.** Kansas wrote
   "the other 262 districts": 290 districts minus 28 rankable, a subtraction the
   model performed itself. Arithmetically true, never computed, never given to
   it. This is the failure the module exists for and it fired unprompted.
2. **A semantically wrong but numerically clean sentence — caught only by
   reading SQL.** "Clark County holds 373 of the state's 769 schools." Clark
   County has 386; `geo_rankings.n_schools` counts the *scoring frame*. Every
   figure was real, so the verifier passed it. **The bug was the label, not the
   model** — the prompt now says "in this district's scored set" and forbids
   comparing those counts to the state total. This class of error is what no
   check here can catch, and the reason drafts are reviewed.
3. **Corpus-level sameness — invisible per page.** 13 of 52 drafts opened with
   "Most…" (the prompt had banned opening with state-name-plus-statistic and
   the model converged on a different formula), and 3 led with `<h2>`. Grepping
   by hand found one of the three, which is why `audit_draft()` is now code and
   runs on every draft: leading/multiple `<h2>`, markdown artifacts, document
   wrapper, unbalanced `<p>`, unexpected tags. A structural failure rejects a
   draft exactly like a factual one.

Calibration note: 7 of the first run's 8 rejections were **false positives** —
half the country numbers its districts ("Laurens 56", "Quincy SD 172",
"Sioux Falls 49-5"), so naming the district correctly tripped the number check.
Digits inside a fact-set district *name* are now allowed. That widening is
narrow on purpose and has a test asserting Kansas's `262` is **still** rejected
after it — a checker that admits derived figures is worth nothing.

**The drafts live in `data/`, which is gitignored** — they exist only on this
VPS and cost real API spend to regenerate. That is deliberate for now
(unreviewed model output doesn't belong in the repo), but it means they are not
backed up. Commit them somewhere tracked once reviewed.

`anthropic` is an **optional** dependency (`pip install -e ".[editorial]"`).
Nothing in the serving path imports it — the site never calls an LLM at
request time, and `draft-editorial` exits with a message if the SDK is absent.
Prompt caching: the system prompt and method explainer are identical across all
51 calls and carry the `cache_control` breakpoint; per-state facts fall after it.

## Testing

```bash
pip install -e ".[dev]"
python -m pytest tests/ -v
```

- `tests/unit/test_crdc_process.py` — column matching, reserve-code cleaning,
  and the non-reporter transparency-grade behavior (the core trust feature)
- `tests/unit/test_scoring.py` — the two v0.2.0 defect locks, now **inverted**
  as CLAUDE.md required: fixtures byte-identical, assertions flipped, so the
  diff is the evidence the defects are fixed rather than a claim. Their peer
  rate is injected via `compute_scores(..., peer_rates=)` because a 3-school
  fixture cannot fill a 1,500-school rolling window. The legacy-parity test was
  deleted with `crdc_process.compute_scores`; a comment marks where it was and
  which commit last held v0.2.0.
- `tests/unit/test_migrations.py` — version ordering, no-replay against a
  pre-migrations DB, rollback on failure, and schema-file drift detection
- `tests/unit/test_queries_cache.py` — `ReportCache` must return byte-identical
  reports to `get_school_report`; the static-page generator depends on it
- `tests/unit/test_static_pages.py` — React/static section parity (rule #10)
- `tests/unit/test_loader.py` — CSV -> SQLite upsert correctness, orphan
  school ID skipping
- `tests/unit/test_search_terms.py` — query tokenizing and state-name/code
  resolution, including multi-word state names
- `tests/unit/test_peers.py` — the 1.0.0 cohort: every letter reachable (the
  v0.2.0 failure was structural, not a wrong threshold), no small school
  accused, silent peers excluded from the bar, determinism under row shuffle,
  and anti-gaming (reporting 1 against an expectation of 40 grades the same as
  reporting 0, because the cutoffs are public)
- `tests/unit/test_indexing.py` — the noindex predicate exists in Python and
  SQL; a test asserts they agree row-for-row, since disagreement means a page
  is noindexed while still in the sitemap
- `tests/unit/test_district_slugs.py` — uniqueness, per-state scoping,
  stability across runs, and the trailing-number case ("Fremont Re-2")
- `tests/web/test_api.py` — FastAPI endpoint behavior, including that a
  non-scoreable school never returns a fabricated `safety_score`, and the
  search regression: a district search must report the true `total`, must page
  without overlap, and must not bury the searched-for school behind the cap.
  Also covers the level filter's "serves this level" semantics (a K-12 must
  match all three levels, an ungraded school none), unscored schools sorting
  last in both safety directions, and the map returning all matches while
  reporting what it can't plot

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
`482217012918` — 14,229 students, expected ~161 incidents, reported none)
report zero or near-zero incidents in every category, which is genuine (no
physical campus means no fights/weapons), not evasive non-reporting. They are
the largest E-graded schools on the site, so this is the most visible way the
method is wrong.

**Correction (2026-08-11):** this section used to say the fix was to key on
`schools.school_type` (CCD's `SCH_TYPE_TEXT`) "which does distinguish virtual
schools." **It does not.** The loaded column has exactly four values — Regular
School (92,719), Alternative School (5,769), Special Education School (1,968),
Career and Technical School (1,611). There is no virtual flag in the data we
load, so that fix is unavailable without adding a column in `pipeline/ccd.py`.

Interim handling in `pipeline/peers.py`: name-matched virtual schools are
excluded from the peer **baseline**, so their genuine zeros don't drag the
cohort's bar down — but they are still graded, still land in E at scale, and
their pages carry an explicit caveat saying the flag is very likely a false
positive. Do not remove that caveat: "site accuses online school of hiding
assaults" is the headline it exists to prevent. The real fix is a follow-up
ticket against `pipeline/ccd.py` to load a virtual indicator.
