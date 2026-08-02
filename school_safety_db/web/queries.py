"""Raw sqlite3 queries backing the API. Kept out of api.py so route handlers
stay thin and the SQL is easy to find/test in isolation.
"""

import sqlite3

from school_safety_db.web.narrative import build_verdict


def search_schools(conn: sqlite3.Connection, q: str, state: str | None, limit: int) -> list[dict]:
    like = f"%{q}%"
    where = "(s.name LIKE ? OR s.district_name LIKE ? OR s.city LIKE ?)"
    params: list = [like, like, like]
    if state:
        where += " AND s.state = ?"
        params.append(state.upper())
    params.append(limit)

    rows = conn.execute(
        f"""
        SELECT s.nces_school_id, s.name, s.district_name, s.city, s.state,
               s.latitude, s.longitude,
               sc.safety_score, sc.transparency_grade, sc.scoreable, sc.school_year
        FROM schools s
        LEFT JOIN scores sc ON sc.nces_school_id = s.nces_school_id
            AND sc.school_year = (
                SELECT MAX(school_year) FROM scores WHERE nces_school_id = s.nces_school_id
            )
        WHERE {where}
        ORDER BY s.name
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_school(conn: sqlite3.Connection, nces_school_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM schools WHERE nces_school_id = ?", (nces_school_id,)
    ).fetchone()
    if row is None:
        return None
    school = dict(row)

    latest_year = conn.execute(
        "SELECT MAX(school_year) FROM scores WHERE nces_school_id = ?",
        (nces_school_id,),
    ).fetchone()[0]

    enrollment_row = conn.execute(
        "SELECT enrollment FROM school_years WHERE nces_school_id = ? AND school_year = ?",
        (nces_school_id, latest_year),
    ).fetchone()
    school["enrollment"] = enrollment_row["enrollment"] if enrollment_row else None
    school["school_year"] = latest_year

    if latest_year is None:
        school["scores"] = None
        return school

    score_row = conn.execute(
        "SELECT * FROM scores WHERE nces_school_id = ? AND school_year = ?",
        (nces_school_id, latest_year),
    ).fetchone()
    school["scores"] = dict(score_row) if score_row else None
    return school


def get_school_report(conn: sqlite3.Connection, nces_school_id: str) -> dict | None:
    """Full report-card payload for one school — shared by the /api/schools/{id}
    route and the static-page generator (pipeline/static_pages.py) so both
    render from identical data, never two slightly-different copies."""
    school = get_school(conn, nces_school_id)
    if school is None:
        return None

    scores = school["scores"]
    school_year = school["school_year"]

    mix = {"serious": 0, "moderate": 0, "minor": 0}
    rows = []
    district_avg = state_avg = None
    if school_year:
        incident_rows = get_incident_rows(conn, nces_school_id, school_year)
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
        district_avg = get_district_avg(conn, school["nces_lea_id"], school_year)
        state_avg = get_state_avg(conn, school["state"], school_year)

    peers = []
    district_rank = None
    if school_year:
        peers = get_district_peers(
            conn, nces_school_id, school["nces_lea_id"], school_year
        )
        if scores and scores.get("scoreable") and scores.get("safety_score") is not None:
            district_rank = get_district_rank(
                conn, school["nces_lea_id"], school_year, scores["safety_score"]
            )

    per_k = []
    if scores and scores.get("serious_per_1k") is not None:
        per_k.append({"name": "This school", "value": round(scores["serious_per_1k"], 1)})
    if district_avg is not None:
        per_k.append({"name": "District avg", "value": round(district_avg, 1)})
    if state_avg is not None:
        per_k.append({"name": "State avg", "value": round(state_avg, 1)})

    trend = get_trend(conn, nces_school_id)

    return {
        "nces_school_id": school["nces_school_id"],
        "name": school["name"],
        "district_name": school["district_name"],
        "city": school["city"],
        "state": school["state"],
        "latitude": school["latitude"],
        "longitude": school["longitude"],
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
        "peers": peers,
        "district_rank": district_rank,
        "verdict": build_verdict(scores, district_avg, state_avg),
    }


def get_district_peers(
    conn: sqlite3.Connection, nces_school_id: str, nces_lea_id: str, school_year: str, limit: int = 8
) -> list[dict]:
    """Other schools in the same district, best-scored first, for the
    comparison section on school pages. NULL-score schools sort last
    (DESC puts SQLite NULLs after 1/0)."""
    rows = conn.execute(
        """
        SELECT s.nces_school_id, s.name, s.city, s.grade_low, s.grade_high,
               sc.safety_score, sc.transparency_grade, sc.scoreable
        FROM schools s
        LEFT JOIN scores sc ON sc.nces_school_id = s.nces_school_id
            AND sc.school_year = ?
        WHERE s.nces_lea_id = ? AND s.nces_school_id != ?
        ORDER BY sc.scoreable DESC, sc.safety_score DESC, s.name
        LIMIT ?
        """,
        (school_year, nces_lea_id, nces_school_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_district_rank(
    conn: sqlite3.Connection, nces_lea_id: str, school_year: str, safety_score: float
) -> dict | None:
    """This school's rank among the district's scoreable schools (1 = safest)."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN sc.safety_score > ? THEN 1 ELSE 0 END) AS above
        FROM scores sc
        JOIN schools s ON s.nces_school_id = sc.nces_school_id
        WHERE s.nces_lea_id = ? AND sc.school_year = ? AND sc.scoreable = 1
        """,
        (safety_score, nces_lea_id, school_year),
    ).fetchone()
    if row is None or not row["total"]:
        return None
    return {"rank": (row["above"] or 0) + 1, "total": row["total"]}


def get_incident_rows(conn: sqlite3.Connection, nces_school_id: str, school_year: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT ic.category_code, ic.label, ic.severity_tier, ic.hard_to_hide,
               i.count, i.count_status
        FROM incident_categories ic
        LEFT JOIN incidents i ON i.category_code = ic.category_code
            AND i.nces_school_id = ? AND i.school_year = ?
        ORDER BY ic.severity_tier DESC, ic.label
        """,
        (nces_school_id, school_year),
    ).fetchall()
    return [dict(r) for r in rows]


def get_district_avg(conn: sqlite3.Connection, nces_lea_id: str, school_year: str) -> float | None:
    row = conn.execute(
        """
        SELECT AVG(sc.serious_per_1k) AS avg_rate
        FROM scores sc
        JOIN schools s ON s.nces_school_id = sc.nces_school_id
        WHERE s.nces_lea_id = ? AND sc.school_year = ? AND sc.scoreable = 1
        """,
        (nces_lea_id, school_year),
    ).fetchone()
    return row["avg_rate"] if row else None


def get_state_avg(conn: sqlite3.Connection, state: str, school_year: str) -> float | None:
    row = conn.execute(
        """
        SELECT AVG(sc.serious_per_1k) AS avg_rate
        FROM scores sc
        JOIN schools s ON s.nces_school_id = sc.nces_school_id
        WHERE s.state = ? AND sc.school_year = ? AND sc.scoreable = 1
        """,
        (state, school_year),
    ).fetchone()
    return row["avg_rate"] if row else None


def get_trend(conn: sqlite3.Connection, nces_school_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT school_year, serious_per_1k, safety_score, scoreable
        FROM scores
        WHERE nces_school_id = ?
        ORDER BY school_year
        """,
        (nces_school_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_rankings(
    conn: sqlite3.Connection,
    level: str,
    school_year: str | None,
    state: str | None,
    order: str,
    limit: int,
) -> list[dict]:
    """Ranked geo leaderboard. Always filters rankable=1 — mirrors
    scores.scoreable gating, never surfaces an insufficient-sample geo."""
    if school_year is None:
        row = conn.execute(
            "SELECT MAX(school_year) FROM geo_rankings WHERE level = ? AND rankable = 1", (level,)
        ).fetchone()
        school_year = row[0] if row else None
    if school_year is None:
        return []

    where = "level = ? AND school_year = ? AND rankable = 1"
    params: list = [level, school_year]
    if state:
        where += " AND state = ?"
        params.append(state.upper())
    params.append(limit)

    direction = "ASC" if order == "least_safe" else "DESC"
    rows = conn.execute(
        f"""
        SELECT level, school_year, state, geo_key, display_name,
               n_schools, n_scoreable, avg_serious_per_1k, percentile_rank,
               zhvi_latest, zhvi_month, affordability_percentile
        FROM geo_rankings
        WHERE {where}
        ORDER BY percentile_rank {direction}
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_affordable_safe(
    conn: sqlite3.Connection,
    school_year: str | None,
    state: str | None,
    price_percentile_max: int,
    limit: int,
) -> list[dict]:
    """Cities in the cheapest `price_percentile_max`% (of ZHVI-matched
    cities), ordered by safety percentile. Filter-then-sort, not a blended
    score — see pipeline/rankings.py and CLAUDE.md for the rationale."""
    if school_year is None:
        row = conn.execute(
            "SELECT MAX(school_year) FROM geo_rankings WHERE level = 'city' AND rankable = 1"
        ).fetchone()
        school_year = row[0] if row else None
    if school_year is None:
        return []

    where = (
        "level = 'city' AND school_year = ? AND rankable = 1 "
        "AND zhvi_latest IS NOT NULL AND affordability_percentile >= ?"
    )
    params: list = [school_year, 100 - price_percentile_max]
    if state:
        where += " AND state = ?"
        params.append(state.upper())
    params.append(limit)

    rows = conn.execute(
        f"""
        SELECT level, school_year, state, geo_key, display_name,
               n_schools, n_scoreable, avg_serious_per_1k, percentile_rank,
               zhvi_latest, zhvi_month, affordability_percentile
        FROM geo_rankings
        WHERE {where}
        ORDER BY percentile_rank DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_stats(conn: sqlite3.Connection) -> dict:
    schools = conn.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    scored = conn.execute(
        "SELECT COUNT(*) FROM scores WHERE scoreable = 1"
    ).fetchone()[0]
    insufficient = conn.execute(
        "SELECT COUNT(*) FROM scores WHERE scoreable = 0"
    ).fetchone()[0]
    incidents = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    return {
        "schools": schools,
        "scored_schools": scored,
        "insufficient_data_schools": insufficient,
        "incident_rows": incidents,
    }
