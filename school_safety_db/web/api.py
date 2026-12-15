"""FastAPI app — raw sqlite3 queries, no auth/session layer (public data)."""

import logging
import sqlite3
import sys
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from school_safety_db.config import settings
from school_safety_db.database import get_conn
from school_safety_db.web import queries

app = FastAPI(
    title="School Safety DB API",
    description=(
        "Read-only JSON API over the School Safety Index database: school search, "
        "per-school reports, and district/city/state rankings. All data is public "
        "federal data; there is no authentication."
    ),
    version="1.0.0",
)

# One line per request: method, path, status, latency. The query string is left
# out on purpose so search terms never land in the logs.
access_log = logging.getLogger("school_safety_db.access")
if not access_log.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    access_log.addHandler(_handler)
    access_log.setLevel(logging.INFO)
    access_log.propagate = False


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    status = 500  # what the client sees if the handler raises
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        ms = (time.perf_counter() - start) * 1000
        access_log.info("%s %s %d %.1fms", request.method, request.url.path, status, ms)


# Shared query-parameter types. An out-of-range or unknown value is a 422 with
# a message naming the parameter, not a silent fallback to a default.
StateCode = Annotated[
    str | None,
    Query(pattern="^[A-Za-z]{2}$", description="Two-letter state code, e.g. NV"),
]
SearchText = Annotated[str, Query(max_length=100, description="School, district or city name")]
SchoolLevel = Annotated[
    Literal["elementary", "middle", "high"] | None,
    Query(description="Only schools that serve this level"),
]
SchoolYear = Annotated[
    str | None,
    Query(pattern=r"^\d{4}-\d{2}$", description="Collection year, e.g. 2021-22"),
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    """Liveness plus a real database check: runs the summary counts, so a
    missing file, a locked DB or an un-migrated schema all report 503."""
    try:
        conn = get_conn()
        try:
            counts = queries.get_stats(conn)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "database": "unreachable", "error": type(exc).__name__},
        )
    return {"status": "ok", "database": "ok", "counts": counts}


@app.get("/api/stats")
def stats():
    conn = get_conn()
    try:
        return queries.get_stats(conn)
    finally:
        conn.close()


@app.get("/api/schools/search")
def search(
    q: SearchText = "",
    state: StateCode = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    level: SchoolLevel = None,
    sort: Literal["relevance", "safest", "least_safe", "name"] = "relevance",
):
    conn = get_conn()
    try:
        capped = limit
        found = queries.search_schools(conn, q, state, capped, offset, level, sort)
        results, total = found["results"], found["total"]
        return {
            "results": results,
            "total": total,
            "limit": capped,
            "offset": offset,
            # Lets the UI say "showing 25 of 119" instead of presenting a
            # truncated list as if it were the complete set of matches.
            "has_more": offset + len(results) < total,
        }
    finally:
        conn.close()


@app.get("/api/schools/search/map")
def search_map(q: SearchText = "", state: StateCode = None, level: SchoolLevel = None):
    """All matching schools for the map, not just the current list page.

    Declared before /api/schools/{nces_school_id} only for readability — the
    extra path segment means it could not be shadowed by it anyway.
    """
    conn = get_conn()
    try:
        return queries.search_schools_map(conn, q, state, level)
    finally:
        conn.close()


@app.get("/api/schools/{nces_school_id}")
def get_school(nces_school_id: str):
    conn = get_conn()
    try:
        report = queries.get_school_report(conn, nces_school_id)
        if report is None:
            raise HTTPException(status_code=404, detail="School not found")
        return report
    finally:
        conn.close()


@app.get("/api/schools/{nces_school_id}/trend")
def get_trend(nces_school_id: str):
    conn = get_conn()
    try:
        return {"trend": queries.get_trend(conn, nces_school_id)}
    finally:
        conn.close()


@app.get("/api/rankings")
def rankings(
    level: Literal["state", "district", "city"] = "city",
    state: StateCode = None,
    order: Literal["safest", "least_safe"] = "safest",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    school_year: SchoolYear = None,
):
    conn = get_conn()
    try:
        results = queries.get_rankings(conn, level, school_year, state, order, limit)
        for i, r in enumerate(results, start=1):
            r["rank"] = i
        resolved_year = results[0]["school_year"] if results else school_year
        return {"level": level, "school_year": resolved_year, "results": results}
    finally:
        conn.close()


@app.get("/api/rankings/affordable-safe")
def affordable_safe(
    state: StateCode = None,
    price_percentile_max: Annotated[int, Query(ge=1, le=100)] = 25,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    school_year: SchoolYear = None,
):
    conn = get_conn()
    try:
        results = queries.get_affordable_safe(conn, school_year, state, price_percentile_max, limit)
        for i, r in enumerate(results, start=1):
            r["rank"] = i
        resolved_year = results[0]["school_year"] if results else school_year
        return {
            "school_year": resolved_year,
            "price_percentile_max": price_percentile_max,
            "results": results,
        }
    finally:
        conn.close()


# Local dev convenience only — in production nginx serves frontend/dist/
# directly (see deploy/school-safety-db.nginx.conf's try_files) and this
# mount is unused (see deploy/README.md).
_dist_dir = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _dist_dir.exists():
    app.mount("/assets", StaticFiles(directory=_dist_dir / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        from fastapi.responses import FileResponse

        # Mirrors nginx's `try_files $uri $uri.html $uri/ /index.html` so
        # pipeline/static_pages.py's generated school pages can be checked
        # locally before deploying, not just in production.
        static_page = _dist_dir / f"{full_path}.html"
        if static_page.is_file():
            return FileResponse(static_page)
        return FileResponse(_dist_dir / "index.html")
