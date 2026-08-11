"""FastAPI app — raw sqlite3 queries, no auth/session layer (public data)."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from school_safety_db.config import settings
from school_safety_db.database import get_conn
from school_safety_db.web import queries

app = FastAPI(title="School Safety DB API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/api/stats")
def stats():
    conn = get_conn()
    try:
        return queries.get_stats(conn)
    finally:
        conn.close()


@app.get("/api/schools/search")
def search(
    q: str = "",
    state: str | None = None,
    limit: int = 25,
    offset: int = 0,
    level: str | None = None,
    sort: str = "relevance",
):
    conn = get_conn()
    try:
        capped = min(max(limit, 1), 100)
        offset = max(offset, 0)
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
def search_map(q: str = "", state: str | None = None, level: str | None = None):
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
    level: str = "city",
    state: str | None = None,
    order: str = "safest",
    limit: int = 50,
    school_year: str | None = None,
):
    if level not in ("state", "district", "city"):
        raise HTTPException(status_code=400, detail="level must be one of: state, district, city")
    if order not in ("safest", "least_safe"):
        raise HTTPException(status_code=400, detail="order must be one of: safest, least_safe")

    conn = get_conn()
    try:
        results = queries.get_rankings(conn, level, school_year, state, order, min(limit, 200))
        for i, r in enumerate(results, start=1):
            r["rank"] = i
        resolved_year = results[0]["school_year"] if results else school_year
        return {"level": level, "school_year": resolved_year, "results": results}
    finally:
        conn.close()


@app.get("/api/rankings/affordable-safe")
def affordable_safe(
    state: str | None = None,
    price_percentile_max: int = 25,
    limit: int = 20,
    school_year: str | None = None,
):
    conn = get_conn()
    try:
        results = queries.get_affordable_safe(
            conn, school_year, state, price_percentile_max, min(limit, 100)
        )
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
