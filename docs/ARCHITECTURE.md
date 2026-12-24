# Architecture

Design notes and the reasons behind them. The five decisions that shaped the project most are written up as short records in [decisions/](decisions/README.md). Operational detail (hosts, deploys, nginx) is in [OPERATIONS.md](OPERATIONS.md). Open work is tracked in GitHub issues and listed at the end of this document.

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

A historical prototype (mock data, a Postgres schema, a first-draft scoring script)
is kept outside this repo. This project is the real, buildable version of those ideas.

## Data flow

```
Federal and public sources            Pipeline stages (CLI, run in order)        Outputs
--------------------------            -----------------------------------        -------
NCES CCD directory          ->  load-ccd                                  \
CRDC incident files         ->  process-crdc -> load-incidents             \
NCES school geocodes        ->  load-geocodes                               >  SQLite file
Zillow ZHVI home values     ->  download-zhvi -> load-zhvi                 /
                                compute-scores -> compute-rankings        /

SQLite  ->  FastAPI (read-only JSON under /api/)                 \
SQLite  ->  generate-static-pages, generate-geo-pages,            >  nginx  ->  visitor
            generate-sitemap (pre-rendered HTML in dist/)        /
            React SPA build (search page, school report route)  /
```

1. **Sources.** The Civil Rights Data Collection (CRDC) supplies incident
   counts. The NCES Common Core of Data (CCD) supplies the school directory.
   NCES geocodes supply coordinates. Zillow's ZHVI supplies city home values.
2. **Pipeline.** Each stage is a CLI command in `school_safety_db/cli.py`
   backed by a module in `school_safety_db/pipeline/`. Stages run in a fixed
   order because of foreign keys: schools, then incidents, then scores, then
   rankings.
3. **SQLite.** One file holds everything the site serves. See
   [decisions/0001](decisions/0001-sqlite-over-postgres.md).
4. **Serving.** nginx serves pre-rendered HTML from disk and proxies `/api/`
   to FastAPI. The React app handles search and client-side navigation to a
   school report.

### Why pre-render

A client-rendered page gives a crawler an empty shell, and this site depends
on each school having its own indexable page. So the pipeline writes about
140,000 HTML files that are readable without JavaScript, and nginx serves
them directly. The cost is a second renderer for the school page, which a
parity test keeps in step with the React one. The full reasoning is in
[decisions/0002](decisions/0002-static-prerendering.md).

## Schema overview

Defined in `sql/schema.sqlite.sql`. Everything joins on `nces_school_id`, a
12-character key (7-character district ID plus 5-character school ID).

| Table | One row is | Notes |
|---|---|---|
| `schools` | a school | The spine, from NCES CCD: name, district, address, grade span, coordinates. |
| `school_years` | a school in a year | Enrollment, the denominator for per-1,000 rates. |
| `sources` | a data source | For example `CRDC`. |
| `incident_categories` | an incident type | Our own taxonomy. `severity_tier` (3 serious, 2 moderate, 1 minor, 0 discipline action) is assigned here, never taken from the source. |
| `incidents` | a count for (school, year, source, category) | `count_status` separates a real zero from suppressed or missing data. |
| `id_crosswalk` | a source's school ID mapped to an NCES ID | Trivial for CRDC, whose key already is the NCES ID. Needed once a state source with different IDs is added. |
| `scores` | a school's computed result for a year | `safety_score` (0 to 100), `transparency_grade` (A to F), `scoreable`, `flags`, and the peer inputs behind the grade (`peer_reference_rate`, `expected_incidents`, `reported_ratio`, `categories_reported`, `peer_cohort`). The API reads this table. |
| `scores_archive` | a pre-1.0.0 score | Kept as the rollback and grade-diff source. |
| `home_values_zhvi` | a Zillow city | Latest home value index, joined to cities by state and normalized name. |
| `geo_rankings` | a state, district or city in a year | Average raw serious-incident rate, percentile within its level, `rankable`, and for cities an affordability percentile. |
| `schema_version` | an applied migration | See [decisions/0004](decisions/0004-versioned-sql-migrations.md). |

When `scoreable` is false the site shows "insufficient data" and never a
score.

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
| `/guide/affordable-safe-schools` | 1 | `pipeline/seo_pages.py` |

In total the pipeline writes about 140,000 pre-rendered pages.

**The React app has two routes: `/` (search) and `/schools/:ncesId`.** A
direct load of `/schools/{id}` is answered by nginx with the pre-rendered
file, but a click on a search result navigates inside the SPA and renders
`SchoolReportPage.jsx`. Both renderers are therefore seen by real visitors.

`App.jsx` has no `/rankings` or `/guide` route on purpose. `RankingsPage.jsx`
was deleted when that tier was pre-rendered: nginx serves the static file, and
the site navigation reaches those pages with plain links, so a client route
would be a second renderer to keep in step for no benefit. The rule is:
**when a route becomes pre-rendered, delete its React route in the same
commit.** The school report is the one exception, because search results link
to it client-side (see "Map").

The nginx `@spa` allowlist must track this. It lists only routes that legitimately
fall through to the shell (`schools` only). A pre-rendered route left in that
list means an unknown child path (`/rankings/xyz`) serves a shell with no route to
render it — a 200 with a blank body, i.e. the soft-404 the split was built to kill.

## Crawlability: static HTML per school, not just the SPA

The frontend is a client-rendered React SPA — a crawler/fetcher that doesn't
execute JS sees only `<div id="root"></div>`, no content. Since the whole SEO
strategy is ~100K individually indexable school pages, `pipeline/static_pages.py`
renders each one as a real, self-contained HTML document (title, meta
description, Open Graph tags, JSON-LD `School` structured data, and the full
visible content — score, verdict, incident breakdown — as plain HTML/CSS, no
JS required to read it) directly from `queries.get_school_report()`, the same
function the JSON API uses. `scripts/deploy.sh` runs `generate-static-pages`
right after `npm run build` (order matters — vite empties `dist/` on every
build) and nginx's `try_files $uri $uri.html @spa` serves the static file for
a direct load of `/schools/{id}`, falling back to the SPA shell only for a
school not yet (re)generated.

`pipeline/seo_pages.py` extends the same idea past the school pages:
`/cities/{st}/{slug}` (18,771 pages), `/districts/{st}/{slug}` (18,539),
`/states/{st}` (57), `/states`, `/rankings`, `/methodology`, `/limitations`
and the guide, plus `sitemap.xml` (sharded) and `robots.txt` are
now generated static HTML too, via `generate-geo-pages` and `generate-sitemap`.
School pages cross-link into them — an "Other schools in this district" peer
comparison, the school's district rank, and links up to its city/state and the
methodology page — so the ~100K school pages are internally linked rather than
orphaned. Pipeline order gains `generate-geo-pages` then `generate-sitemap`
after `generate-static-pages` (sitemap last, since it enumerates what the two
generators wrote), and `scripts/deploy.sh` runs all three in that order.
Only the search page has no pre-rendered equivalent of its results.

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
the rollback path is the pre-migration DB file (a sqlite `.backup`).
`scripts/deploy.sh` runs `migrate --check` before restarting the API.

## Scoring method 1.1.0 — the peer cohort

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
- **K-6 schools are `elementary` (1.1.0).** 1.0.0 bucketed on the highest grade
  alone, so a K-6 was held to a middle-school bar and 28% were graded D or E,
  against about 1% of K-5s. A school ending at grade 6 that starts at grade 3 or
  below is now elementary (28.0% to 1.7%). 4-6 and 5-6 schools stay `middle`.
- **K-8 schools are their own group (1.1.0).** Starts at grade 3 or below, ends
  at 7 or 8. The K-6s had been lowering the middle bar; once they left, K-8s
  held to it went from 22.4% D or E to 29.1%. With their own group it is 20.8%.
  Middle schools are now compared only with middle schools, which is a higher
  bar: their D/E share rose from 14.7% to 20.9%.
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

## Scoring reads the database, not the CRDC CSVs

`compute_scores` used to live in `crdc_process.py`, so changing a formula meant
re-parsing 800MB of CRDC CSVs. It now lives in `pipeline/scoring.py` and reads
`incidents ⋈ schools ⋈ school_years` — a ~4-second job. That also lets scoring
see columns CRDC doesn't ship (county FIPS, locale, virtual flags), which the
v2 method needs.

The port happened in two steps on purpose. First the scorer moved,
behaviorally verbatim at METHOD_VERSION 0.2.0, and a field-for-field parity
test against the legacy CSV scorer proved it. Only then did 1.0.0 change the
method. That way every 1.0.0 diff is attributable to the method, not the
move. The parity test and the legacy scorer were deleted with 1.0.0, and a
comment in `test_scoring.py` names the commit that last held them.

**History: why `--verify` reported differences during the port.**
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

## Architecture

- Raw `sqlite3` end-to-end (loader + web API) — no ORM. Deliberate: this
  project has no complex mutable ingestion state (no OCR queue, no dedup
  state machine) — it's CSV batch loads on a periodic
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
  `district_rank` (rank, total, tied) for the "Other schools in this district" comparison, which
  both the static page and the React page render)
- `GET /api/schools/{nces_school_id}/trend` — score history for that school
- `GET /api/health` — 200 with row counts when the database answers, 503 when it does not
- `GET /api/stats` — DB summary counts

Query parameters are validated by FastAPI before any SQL runs: `limit` is
1 to 100 on search (1 to 200 on rankings), `offset` is 0 or more, `sort`,
`level` and `order` are closed sets, `state` is a two-letter code, and `q` is
at most 100 characters. A bad value returns 422 naming the parameter; nothing
falls back to a default. Interactive docs are at `/docs`, the schema at
`/openapi.json`. Every request is logged as `METHOD path status latency` on
the `school_safety_db.access` logger, without the query string.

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

## Map

`frontend/src/components/SchoolMap.jsx` — Leaflet + free OpenStreetMap tiles
(no API key, matches every other data source in this project). Uses
`CircleMarker` (SVG, colored via `scoreColor()`) rather than Leaflet's
default pin `Marker`, which deliberately avoids the well-known
marker-icon-doesn't-bundle-correctly-with-Vite issue entirely. Used on
`SearchPage` (list/map toggle; the map plots **all** matches via
`/api/schools/search/map`, capped at 1,000 — see "Map view plots every match")
and `SchoolReportPage` (single marker).

**The school page has two renderers, and visitors see both.** On a direct
load of `/schools/{id}` (a search engine result, a shared link, a refresh),
nginx's `try_files $uri $uri.html @spa` serves
`frontend/dist/schools/{id}.html` and the SPA never loads. A visitor who
clicks a result on the search page is navigated client-side by React Router
and sees `SchoolReportPage.jsx` instead. Neither path is dead code, so the two
must stay in step.

This went wrong once. The map was added to the React component first and
deployed. It was missing for every visitor who loaded a school page directly,
because the static page (built earlier for crawlability) had no map at all.
**Any feature added to `SchoolReportPage.jsx` needs the equivalent in
`pipeline/static_pages.py`, and the reverse.** This is enforced rather than
remembered: `tests/unit/test_static_pages.py` checks both source files for
every user-visible section and fails if either lacks one. An intentional
divergence has to be declared in `KNOWN_DIVERGENCES` with a written reason,
and a second test fails once a declared divergence is resolved, so the
allowlist cannot fill up with stale entries. It documents one real gap today:
the **Trend** card is React-only (only one CRDC year is loaded, so the chart
is a single point), so it is absent from directly loaded pages
([#6](https://github.com/tyler-carey-001/school-safety-db/issues/6)).

The static pages now embed their own map as a progressive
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
login, so no API key is needed. `--backend api` uses the SDK. Two things the CLI backend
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
- `tests/unit/test_static_pages.py` — React/static section parity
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

## Known limitations and next steps

Each item is an open GitHub issue.

**Data**

- [#1](https://github.com/tyler-carey-001/school-safety-db/issues/1) Load more CRDC collection years. Only one year is loaded, so the
  trend chart shows a single point and there are no real multi-year trends.
- [#2](https://github.com/tyler-carey-001/school-safety-db/issues/2) Decide on a scheduled data refresh. The pipeline is run by hand.
- [#7](https://github.com/tyler-carey-001/school-safety-db/issues/7) Add state-level incident sources (FL SESIR, NY VADIR, TX TEA).
  `id_crosswalk`'s fuzzy-matching path exists in the schema but nothing
  exercises it yet, since CRDC's IDs already are NCES IDs.
- [#8](https://github.com/tyler-carey-001/school-safety-db/issues/8) Load enrollment from CCD Membership. That file has no stable
  scriptable download link (unlike the Directory file; see `ccd.py`), so
  `school_years.enrollment` is backfilled from CRDC's own `Enrollment.csv`
  via `load-incidents`. If a CCD membership file is obtained, load it first:
  the loader's `COALESCE` logic never overwrites an existing value.

**Scoring**

- [#4](https://github.com/tyler-carey-001/school-safety-db/issues/4) Consider raising `--min-scoreable` for city rankings. With the
  default of 5, small towns tie at the top.
- [#5](https://github.com/tyler-carey-001/school-safety-db/issues/5) Load a virtual-school indicator so online schools are not graded as
  non-reporters. Details in the next section.

**Frontend**

- [#6](https://github.com/tyler-carey-001/school-safety-db/issues/6) Static school pages lack the Trend card that the React page has.

Not planned as issues: a browser extension, and payments or subscriptions.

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
assaults" is the headline it exists to prevent. The real fix is to load a virtual
indicator in `pipeline/ccd.py` ([#5](https://github.com/tyler-carey-001/school-safety-db/issues/5)).
