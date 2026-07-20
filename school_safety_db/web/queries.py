"""Raw sqlite3 queries backing the API. Kept out of api.py so route handlers
stay thin and the SQL is easy to find/test in isolation.
"""

import sqlite3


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
