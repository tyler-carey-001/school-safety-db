"""FastAPI app — raw sqlite3 queries, no auth/session layer (public data)."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from school_safety_db.config import settings
from school_safety_db.database import get_conn
from school_safety_db.web import queries
from school_safety_db.web.narrative import build_verdict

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
def search(q: str = "", state: str | None = None, limit: int = 25):
    conn = get_conn()
    try:
        results = queries.search_schools(conn, q, state, min(limit, 100))
        return {"results": results}
    finally:
        conn.close()


@app.get("/api/schools/{nces_school_id}")
def get_school(nces_school_id: str):
    conn = get_conn()
    try:
        school = queries.get_school(conn, nces_school_id)
        if school is None:
            raise HTTPException(status_code=404, detail="School not found")

        scores = school["scores"]
        school_year = school["school_year"]

        mix = {"serious": 0, "moderate": 0, "minor": 0}
        rows = []
        district_avg = state_avg = None
        if school_year:
            incident_rows = queries.get_incident_rows(conn, nces_school_id, school_year)
            # tier 3 = serious, tier 2 = moderate mix bucket, tier 1 = minor,
            # tier 0 (suspensions/expulsions) is a discipline action, not an
            # incident — excluded from the incident breakdown/mix.
            tier_key = {3: "serious", 2: "moderate", 1: "minor"}
            for r in incident_rows:
                tier = r["severity_tier"]
                bucket = tier_key.get(tier)
                count = r["count"] or 0
                if bucket:
                    mix[bucket] += count
                if tier >= 1:
                    rows.append(
                        {
                            "label": r["label"],
                            "count": r["count"],
                            "count_status": r["count_status"],
                            "tier": bucket,
                        }
                    )
            district_avg = queries.get_district_avg(conn, school["nces_lea_id"], school_year)
            state_avg = queries.get_state_avg(conn, school["state"], school_year)

        per_k = []
        if scores and scores.get("serious_per_1k") is not None:
            per_k.append({"name": "This school", "value": round(scores["serious_per_1k"], 1)})
        if district_avg is not None:
            per_k.append({"name": "District avg", "value": round(district_avg, 1)})
        if state_avg is not None:
            per_k.append({"name": "State avg", "value": round(state_avg, 1)})

        trend = queries.get_trend(conn, nces_school_id)

        return {
            "nces_school_id": school["nces_school_id"],
            "name": school["name"],
            "district_name": school["district_name"],
            "city": school["city"],
            "state": school["state"],
            "grade_low": school["grade_low"],
            "grade_high": school["grade_high"],
            "enrollment": school["enrollment"],
            "school_year": school_year,
            "safety_score": scores["safety_score"] if scores else None,
            "transparency_grade": scores["transparency_grade"] if scores else None,
            "scoreable": bool(scores["scoreable"]) if scores else False,
            "mix": mix,
            "perK": per_k,
            "rows": rows,
            "trend": trend,
            "verdict": build_verdict(scores, district_avg, state_avg),
        }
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
# directly and this mount is unused (see deploy/README.md).
_dist_dir = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _dist_dir.exists():
    app.mount("/assets", StaticFiles(directory=_dist_dir / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        index = _dist_dir / "index.html"
        from fastapi.responses import FileResponse

        return FileResponse(index)
