# School Safety Index

Safety scores for every U.S. public school, built from federal incident data, with a published method and no score where the data can't support one.

**Live site: https://schoolsafetyindex.com**

[![CI](https://github.com/tyler-carey-001/school-safety-db/actions/workflows/ci.yml/badge.svg)](https://github.com/tyler-carey-001/school-safety-db/actions/workflows/ci.yml)
![Python coverage](https://img.shields.io/badge/python%20coverage-54%25-yellow)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12-blue)

| Search | School report | Map |
|---|---|---|
| ![Search results with score chips and a colour legend](docs/img/search.png) | ![A school report with its score, reporting grade and verdict](docs/img/school.png) | ![Map of matching schools coloured by score](docs/img/map.png) |

## What it does

- **Scores each school against the nation.** Reported incidents from the federal Civil Rights Data Collection are weighted by severity, normalized per 1,000 students, and ranked as a percentile among all scored schools.
- **Grades the reporting, not just the incidents.** Each school's record is compared with about 1,500 schools of similar size and grade range. A school that reported far less than its peers gets no safety score at all, because an empty record is not evidence of safety.
- **Serves it fast and crawlable.** Every school, district, city and state has its own pre-rendered HTML page, plus a search app with a map and a read-only JSON API.

## Data scale

Figures from the production database (2021-22 collection):

| | |
|---|---|
| Schools | 102,067 |
| Schools with a published score | 55,217 |
| Schools with a record too thin to score | 40,037 |
| Incident rows | 1,619,318 |
| Pre-rendered pages | about 140,000 (102,067 school, 18,771 city, 18,539 district, plus state, rankings and guide pages) |

About 4 in 10 schools get no score. That is deliberate: see [the method](https://schoolsafetyindex.com/methodology) and [its limitations](https://schoolsafetyindex.com/limitations).

## Architecture

```mermaid
flowchart LR
  subgraph Sources[Federal and public datasets]
    CRDC[CRDC<br/>incident counts]
    CCD[NCES CCD<br/>school directory]
    GEO[NCES geocodes]
    ZHVI[Zillow ZHVI<br/>home values]
  end

  subgraph Pipeline[Batch pipeline · Typer CLI]
    LOAD[load and clean]
    SCORE[peer cohorts,<br/>scores and grades]
    RANK[district, city and<br/>state rankings]
  end

  DB[(SQLite)]

  subgraph Serve[Serving]
    API[FastAPI<br/>read-only JSON]
    GEN[page generator<br/>~140k static HTML]
    SPA[React SPA<br/>search and map]
  end

  NGINX[nginx on a VPS]
  USER((Visitor))

  CRDC --> LOAD
  CCD --> LOAD
  GEO --> LOAD
  ZHVI --> LOAD
  LOAD --> SCORE --> RANK --> DB
  DB --> API
  DB --> GEN
  API --> SPA
  GEN --> NGINX
  SPA --> NGINX
  API --> NGINX
  NGINX --> USER
```

The pipeline runs offline and writes one SQLite file. At request time nothing is computed: nginx serves a static page if one exists, otherwise the React app, which calls the API. More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tech stack

| Layer | Tools |
|---|---|
| Pipeline | Python 3.10+, Typer, pandas, raw `sqlite3` |
| Database | SQLite, versioned SQL migrations |
| API | FastAPI, pydantic-settings |
| Frontend | React 18, Vite, react-router, react-leaflet, Recharts |
| Static pages | Python string templates, zero required JavaScript |
| Serving | nginx, systemd, one VPS |
| Tests | pytest, Vitest and React Testing Library, Playwright |
| CI | GitHub Actions: ruff, ESLint, Prettier, tests on Python 3.10 and 3.12, Docker build and browser smoke tests |

## Quickstart

You need Docker. From a clean clone:

```bash
make up
```

This builds a sample database (216 schools in whole districts from Nevada, Rhode Island and Delaware), generates the static pages and starts the stack. It takes about a minute.

- Site: http://localhost:8080
- API docs: http://localhost:8080/docs
- Health check: http://localhost:8080/api/health

Stop it with `make down`.

Without Docker (Python 3.10+ and Node 20+):

```bash
make setup
```

```bash
make dev
```

`make dev` runs the API on port 8001 and the Vite dev server on port 5173, both on the sample database. `make help` lists every target.

The sample's scores are copied from a full national run, not recomputed, because a score is a percentile among all U.S. schools and can't be reproduced from 216 of them.

## Tests

```bash
make test
```

```bash
make lint
```

| Suite | Count | Covers |
|---|---|---|
| pytest | 180 | scoring and peer grading, migrations, search and API contracts, React and static page parity, editorial fact checks |
| Vitest | 53 | API client, score chip, severity bar, incident table, search flow |
| Playwright | 4 | home, search to report, pre-rendered page, real 404s (run with `make e2e` against `make up`) |

Python line coverage is 54%. The scoring, grading and API modules are covered closely; the download and bulk-load commands that need the full federal files are not.

## API

Read-only, no key. Query parameters are validated and a bad value returns a 422 that names the parameter.

| Endpoint | Returns |
|---|---|
| `GET /api/schools/search` | ranked matches with `total`, paged |
| `GET /api/schools/search/map` | every match with coordinates |
| `GET /api/schools/{id}` | the full report for one school |
| `GET /api/rankings` | district, city or state rankings |
| `GET /api/health` | database status and row counts |

Interactive docs are at `/docs` when you run the project locally. The live site only exposes `/api/`, so `/docs` is not served there.

## Deployment

The live site runs on one VPS. `scripts/deploy.sh` runs on the host in seven steps: run the tests, build the frontend, sync code to the production directory, apply database migrations, restart the API under systemd and health-check it, then regenerate the static pages and sitemap in place so the site keeps serving during the roughly seven-minute rebuild. nginx serves static files directly and proxies `/api/` to FastAPI. Details and the runbook are in [docs/OPERATIONS.md](docs/OPERATIONS.md).

## Design decisions

Short records of the choices that shaped the project, each with the alternatives and the costs:

1. [SQLite over Postgres](docs/decisions/0001-sqlite-over-postgres.md)
2. [Static pre-rendering](docs/decisions/0002-static-prerendering.md)
3. [Peer-relative transparency grading](docs/decisions/0003-peer-relative-transparency-grading.md)
4. [Versioned SQL migrations](docs/decisions/0004-versioned-sql-migrations.md)
5. [LLM-drafted editorials verified against SQL](docs/decisions/0005-llm-editorials-verified-against-sql.md)

## Known limitations and next steps

- One collection year (2021-22) is loaded, so there are no real trends yet ([#1](https://github.com/tyler-carey-001/school-safety-db/issues/1)).
- The data is what schools reported. It can undercount, and the site says so on every page.
- Online schools can be graded as low reporters because there is no federal virtual-school flag to load ([#5](https://github.com/tyler-carey-001/school-safety-db/issues/5)).
- Federal data only; state sources would add detail ([#7](https://github.com/tyler-carey-001/school-safety-db/issues/7)).

The full list is in [the issue tracker](https://github.com/tyler-carey-001/school-safety-db/issues) and at the end of [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Data sources

U.S. Department of Education Civil Rights Data Collection, NCES Common Core of Data, NCES school geocodes, and the Zillow Home Value Index. Map tiles are from OpenStreetMap.

## License

The code is released under the [MIT License](LICENSE). The underlying data belongs to its sources above.
