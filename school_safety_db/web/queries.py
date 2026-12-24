"""Raw sqlite3 queries backing the API. Kept out of api.py so route handlers
stay thin and the SQL is easy to find/test in isolation.
"""

import bisect
import re
import sqlite3

from school_safety_db.states import state_code_for_token
from school_safety_db.web.narrative import build_verdict

_TOKEN_SPLIT = re.compile(r"[\s,]+")

# Map a CCD grade code to an ordinal. PK/N (prekindergarten/nursery) sit below
# KG; '01'..'13' are their own numbers. AE (adult ed), UG (ungraded) and M
# deliberately fall through to NULL — ~1,950 schools have no meaningful grade
# span, and a level filter should exclude them rather than guess.
_GRADE_ORD = (
    "CASE WHEN {c} IN ('PK','N') THEN -1 WHEN {c}='KG' THEN 0 "
    "WHEN {c} GLOB '[0-9][0-9]' THEN CAST({c} AS INTEGER) END"
)
_LO = _GRADE_ORD.format(c="s.grade_low")
_HI = _GRADE_ORD.format(c="s.grade_high")

# "Serves this level", not "is classified as this level" — a K-12 school shows
# up under all three, which is what a parent filtering for "elementary" wants.
# Bucketing each school into exactly one level would hide K-8s from both the
# elementary and middle filters.
SCHOOL_LEVELS = {
    "elementary": f"({_LO}) <= 5 AND ({_HI}) >= -1",
    "middle": f"({_LO}) <= 8 AND ({_HI}) >= 6",
    "high": f"({_HI}) >= 9 AND ({_LO}) <= 12",
}

# Non-scoreable and unscored schools sort last in BOTH directions — "least
# safe first" must not open with a wall of schools that have no score at all.
_UNSCORED_LAST = "CASE WHEN sc.scoreable = 1 AND sc.safety_score IS NOT NULL THEN 0 ELSE 1 END"
SORT_ORDERS = {
    "relevance": "relevance, s.name, s.nces_school_id",
    "safest": f"{_UNSCORED_LAST}, sc.safety_score DESC, s.name, s.nces_school_id",
    "least_safe": f"{_UNSCORED_LAST}, sc.safety_score ASC, s.name, s.nces_school_id",
    "name": "s.name, s.nces_school_id",
}


def _search_where(q: str, state: str | None, level: str | None) -> tuple[str, list]:
    """Build the shared WHERE for the list, count and map queries.

    One builder for all three so a filter can never apply to the list but not
    the map (or the count), which would put the three views out of agreement.
    """
    parts: list[str] = []
    params: list = []
    for text, code in _search_terms(q):
        like = f"%{text}%"
        conds = ["s.name LIKE ?", "s.district_name LIKE ?", "s.city LIKE ?"]
        params += [like, like, like]
        if code:
            conds.append("s.state = ?")
            params.append(code)
        parts.append("(" + " OR ".join(conds) + ")")
    if state:
        parts.append("s.state = ?")
        params.append(state.upper())
    if level in SCHOOL_LEVELS:
        parts.append(f"({SCHOOL_LEVELS[level]})")
    return (" AND ".join(parts) if parts else ""), params


def _search_terms(q: str) -> list[tuple[str, str | None]]:
    """Split a query into (text, state_code) terms.

    Adjacent tokens are greedily joined when they spell a multi-word state
    ("new mexico", "district of columbia"), so those resolve to a state code
    instead of being matched as two unrelated words.
    """
    raw = [t for t in _TOKEN_SPLIT.split(q.strip()) if t]
    terms: list[tuple[str, str | None]] = []
    i = 0
    while i < len(raw):
        for span in (3, 2):
            if i + span <= len(raw):
                joined = " ".join(raw[i : i + span])
                code = state_code_for_token(joined)
                if code:
                    terms.append((joined, code))
                    i += span
                    break
        else:
            terms.append((raw[i], state_code_for_token(raw[i])))
            i += 1
    return terms


def search_schools(
    conn: sqlite3.Connection,
    q: str,
    state: str | None,
    limit: int,
    offset: int = 0,
    level: str | None = None,
    sort: str = "relevance",
) -> dict:
    """Search schools by name / district / city / state.

    Every term must match *something* (AND across terms, OR across columns),
    so "silver lake elementary reno" works even though no single column holds
    the whole string. Results are relevance-ordered before the LIMIT is
    applied — with a plain alphabetical sort, a broad query like a district
    name pushed the school you actually wanted past the cap and the UI showed
    a truncated list as if it were complete.

    `level` is one of SCHOOL_LEVELS ("serves this level" — a K-12 matches all
    three); `sort` is one of SORT_ORDERS. Unknown values of either fall back to
    no filter / relevance rather than erroring, so a stale bookmarked URL
    degrades to a plain search instead of a 422.

    Returns {"results": [...], "total": N} — the total is the full match count
    ignoring limit/offset, so callers can say "showing 25 of 119" rather than
    silently dropping the rest.
    """
    terms = _search_terms(q)
    where, where_params = _search_where(q, state, level)
    if not where:
        return {"results": [], "total": 0}

    # Relevance tiers: exact name, name prefix, name substring, all terms
    # somewhere in the name, then district/city-only matches.
    ql = q.strip().lower()
    rank_sql = "0"
    rank_params: list = []
    if ql:
        all_terms_in_name = " AND ".join(["s.name LIKE ?"] * len(terms))
        rank_sql = f"""
            CASE
                WHEN LOWER(s.name) = ? THEN 0
                WHEN LOWER(s.name) LIKE ? THEN 1
                WHEN LOWER(s.name) LIKE ? THEN 2
                WHEN {all_terms_in_name} THEN 3
                WHEN LOWER(s.district_name) LIKE ? THEN 4
                ELSE 5
            END
        """
        rank_params = [ql, f"{ql}%", f"%{ql}%"] + [f"%{text}%" for text, _ in terms] + [f"%{ql}%"]

    total = conn.execute(f"SELECT COUNT(*) FROM schools s WHERE {where}", where_params).fetchone()[0]

    rows = conn.execute(
        f"""
        SELECT s.nces_school_id, s.name, s.district_name, s.city, s.state,
               s.latitude, s.longitude,
               sc.safety_score, sc.transparency_grade, sc.scoreable, sc.school_year,
               {rank_sql} AS relevance
        FROM schools s
        LEFT JOIN scores sc ON sc.nces_school_id = s.nces_school_id
            AND sc.school_year = (
                SELECT MAX(school_year) FROM scores WHERE nces_school_id = s.nces_school_id
            )
        WHERE {where}
        ORDER BY {SORT_ORDERS.get(sort, SORT_ORDERS["relevance"])}
        LIMIT ? OFFSET ?
        """,
        rank_params + where_params + [limit, offset],
    ).fetchall()

    results = []
    for r in rows:
        d = dict(r)
        d.pop("relevance", None)
        results.append(d)
    return {"results": results, "total": total}


# Enough to cover the largest single district (853 schools) and largest city
# (798) in full, so every realistic text search maps completely. Only a bare
# state browse exceeds it — CA alone is 10,432 schools / ~1.2 MB, which is a
# payload and a marker count nobody needs to see at once.
MAP_MARKER_CAP = 1000


def search_schools_map(
    conn: sqlite3.Connection,
    q: str,
    state: str | None,
    level: str | None = None,
    cap: int = MAP_MARKER_CAP,
) -> dict:
    """Every matching school with coordinates, for the map view.

    Separate from `search_schools` because the map needs *all* matches (not
    one page) but only five fields per school — sending the full list payload
    for 853 schools would be ~249 KB where this is ~102 KB.

    `total` counts all matches; `plotted` counts those with coordinates
    (~98.2% of schools are geocoded). Both are reported so the UI can say what
    it is not showing instead of quietly dropping schools off the map.
    """
    where, params = _search_where(q, state, level)
    if not where:
        return {"markers": [], "total": 0, "plotted": 0, "truncated": False}

    total = conn.execute(f"SELECT COUNT(*) FROM schools s WHERE {where}", params).fetchone()[0]

    rows = conn.execute(
        f"""
        SELECT s.nces_school_id, s.name, s.latitude, s.longitude,
               sc.safety_score, sc.scoreable
        FROM schools s
        LEFT JOIN scores sc ON sc.nces_school_id = s.nces_school_id
            AND sc.school_year = (
                SELECT MAX(school_year) FROM scores WHERE nces_school_id = s.nces_school_id
            )
        WHERE {where} AND s.latitude IS NOT NULL AND s.longitude IS NOT NULL
        ORDER BY s.name, s.nces_school_id
        LIMIT ?
        """,
        params + [cap + 1],
    ).fetchall()

    truncated = len(rows) > cap
    return {
        "markers": [dict(r) for r in rows[:cap]],
        "total": total,
        "plotted": min(len(rows), cap),
        "truncated": truncated,
    }


def get_school(conn: sqlite3.Connection, nces_school_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM schools WHERE nces_school_id = ?", (nces_school_id,)).fetchone()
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
                        "code": r["category_code"],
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
        peers = get_district_peers(conn, nces_school_id, school["nces_lea_id"], school_year)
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
        # Needed to explain an ABSENT score, which ~42% of pages now do:
        # "schools this size typically report about N; this one reported almost
        # none." Both renderers read these off the report, so leaving them out
        # silently degrades every D/E page to a generic message — and drops the
        # virtual-school caveat that keeps a cyber charter from reading as an
        # accusation.
        "expected_incidents": scores["expected_incidents"] if scores else None,
        "flags": scores["flags"] if scores else None,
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
    """This school's rank among the district's scoreable schools (1 = highest
    score). Schools with an equal score share a rank; `tied` says so."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN sc.safety_score > ? THEN 1 ELSE 0 END) AS above,
               SUM(CASE WHEN sc.safety_score = ? THEN 1 ELSE 0 END) AS same
        FROM scores sc
        JOIN schools s ON s.nces_school_id = sc.nces_school_id
        WHERE s.nces_lea_id = ? AND sc.school_year = ? AND sc.scoreable = 1
        """,
        (safety_score, safety_score, nces_lea_id, school_year),
    ).fetchone()
    if row is None or not row["total"]:
        return None
    return {"rank": (row["above"] or 0) + 1, "total": row["total"], "tied": (row["same"] or 0) > 1}


# ----------------------------------------------------------------------
# Bulk path for static-page generation
# ----------------------------------------------------------------------
# get_school_report() issues 7 queries per school. That's right for an API
# serving one school per request, and badly wrong for generate-static-pages,
# which calls it 102,067 times: ~714K queries, of which 204K are full
# aggregate scans of scores ⋈ schools to recompute district and state averages
# that only have 17,624 and 52 distinct values respectively.
#
# ReportCache loads each of those tables exactly once and serves reports from
# memory. It must produce output *identical* to get_school_report — that is
# what makes it safe, and it is enforced by
# tests/unit/test_queries_cache.py::test_cached_report_matches_uncached, which
# diffs the two over a real sample rather than trusting the reimplementation.
#
# The API deliberately keeps using the per-school path: it would gain nothing
# from holding the whole corpus resident, and the cache has no invalidation.


def _peer_sort_key(peer: dict):
    """Reproduces SQLite's `ORDER BY sc.scoreable DESC, sc.safety_score DESC,
    s.name` for get_district_peers. SQLite sorts NULLs first ascending, so a
    DESC column puts them last — hence the explicit "None is biggest" ranks
    rather than a plain negation, which would raise on None.
    """
    scoreable = peer["scoreable"]
    score = peer["safety_score"]
    name = peer["name"]
    return (
        2 if scoreable is None else (0 if scoreable else 1),
        (1, 0.0) if score is None else (0, -score),
        (name is None, name or ""),
    )


class ReportCache:
    """All data `get_school_report` needs, loaded once and held in memory.

    Memory scales with the incidents table (~1.6M rows at 2021-22 scale).
    Built for a batch job that then exits, not for a long-lived process.
    """

    def __init__(self, conn: sqlite3.Connection):
        self.schools = {r["nces_school_id"]: dict(r) for r in conn.execute("SELECT * FROM schools")}

        # Latest scored year per school, matching get_school's MAX(school_year).
        # scores_by_year holds the *same* dict objects keyed by (school, year) —
        # get_district_peers joins on the requesting school's year, not each
        # peer's latest, so the per-year index is needed as well. Sharing the
        # objects keeps this from doubling the resident score table.
        self.scores: dict[str, dict] = {}
        self.scores_by_year: dict[tuple[str, str], dict] = {}
        for r in conn.execute("SELECT * FROM scores ORDER BY school_year"):
            row = dict(r)
            self.scores_by_year[(row["nces_school_id"], row["school_year"])] = row
            self.scores[row["nces_school_id"]] = row  # later year overwrites

        self.enrollment = {
            (r["nces_school_id"], r["school_year"]): r["enrollment"]
            for r in conn.execute("SELECT nces_school_id, school_year, enrollment FROM school_years")
        }

        # Full score history per school, ascending — get_trend's shape.
        self.trend: dict[str, list[dict]] = {}
        for r in conn.execute(
            "SELECT nces_school_id, school_year, serious_per_1k, safety_score, scoreable "
            "FROM scores ORDER BY nces_school_id, school_year"
        ):
            row = dict(r)
            self.trend.setdefault(row.pop("nces_school_id"), []).append(row)

        # The taxonomy, in get_incident_rows' order. Every school's incident
        # list is this list LEFT JOINed to its own counts, so a category the
        # school never reported still appears with count=None.
        self.categories = [
            dict(r)
            for r in conn.execute(
                "SELECT category_code, label, severity_tier, hard_to_hide "
                "FROM incident_categories ORDER BY severity_tier DESC, label"
            )
        ]

        self.incidents: dict[tuple[str, str], dict[str, tuple]] = {}
        for r in conn.execute(
            "SELECT nces_school_id, school_year, category_code, count, count_status FROM incidents"
        ):
            key = (r["nces_school_id"], r["school_year"])
            self.incidents.setdefault(key, {})[r["category_code"]] = (
                r["count"],
                r["count_status"],
            )

        # The two aggregates that dominated the old cost: one GROUP BY each
        # instead of one full scan per school.
        self.district_avg = {
            (r["nces_lea_id"], r["school_year"]): r["avg_rate"]
            for r in conn.execute(
                """
                SELECT s.nces_lea_id, sc.school_year, AVG(sc.serious_per_1k) AS avg_rate
                FROM scores sc
                JOIN schools s ON s.nces_school_id = sc.nces_school_id
                WHERE sc.scoreable = 1
                GROUP BY s.nces_lea_id, sc.school_year
                """
            )
        }
        self.state_avg = {
            (r["state"], r["school_year"]): r["avg_rate"]
            for r in conn.execute(
                """
                SELECT s.state, sc.school_year, AVG(sc.serious_per_1k) AS avg_rate
                FROM scores sc
                JOIN schools s ON s.nces_school_id = sc.nces_school_id
                WHERE sc.scoreable = 1
                GROUP BY s.state, sc.school_year
                """
            )
        }

        # Peers and district rank are two more per-school queries in the
        # uncached path (another ~204K over the full run). Both only ever
        # depend on (district, year), so group the districts once here and
        # memoize each district's ordering the first time it's asked for.
        self._district_members: dict[str, list[dict]] = {}
        for school in self.schools.values():
            self._district_members.setdefault(school["nces_lea_id"], []).append(school)
        self._peers_by_district: dict[tuple[str, str], list[dict]] = {}
        self._rank_by_district: dict[tuple[str, str], tuple[int, list[float]]] = {}

    def school_ids(self) -> list[str]:
        return list(self.schools)

    def _district_peers(
        self, nces_school_id: str, nces_lea_id: str, school_year: str, limit: int = 8
    ) -> list[dict]:
        """In-memory equivalent of get_district_peers.

        The SQL orders the whole district and only then drops the requesting
        school, so the ordering is a property of (district, year) alone and is
        computed once per district rather than once per school.
        """
        key = (nces_lea_id, school_year)
        ordered = self._peers_by_district.get(key)
        if ordered is None:
            ordered = []
            for school in self._district_members.get(nces_lea_id, ()):
                sc = self.scores_by_year.get((school["nces_school_id"], school_year))
                ordered.append(
                    {
                        "nces_school_id": school["nces_school_id"],
                        "name": school["name"],
                        "city": school["city"],
                        "grade_low": school["grade_low"],
                        "grade_high": school["grade_high"],
                        "safety_score": sc["safety_score"] if sc else None,
                        "transparency_grade": sc["transparency_grade"] if sc else None,
                        "scoreable": sc["scoreable"] if sc else None,
                    }
                )
            ordered.sort(key=_peer_sort_key)
            self._peers_by_district[key] = ordered

        # Peer dicts are shared between the schools of a district — this is a
        # read-only batch structure, so don't mutate what comes back.
        out = []
        for peer in ordered:
            if peer["nces_school_id"] == nces_school_id:
                continue
            out.append(peer)
            if len(out) == limit:
                break
        return out

    def _district_rank(self, nces_lea_id: str, school_year: str, safety_score: float) -> dict | None:
        """In-memory equivalent of get_district_rank.

        `total` counts every scoreable school in the district-year, including
        any with a NULL safety_score, because the SQL's COUNT(*) does. Those
        NULLs are excluded from `above` for the same reason: SQL's
        `safety_score > ?` is never true for NULL.
        """
        key = (nces_lea_id, school_year)
        cached = self._rank_by_district.get(key)
        if cached is None:
            total = 0
            ranked: list[float] = []
            for school in self._district_members.get(nces_lea_id, ()):
                sc = self.scores_by_year.get((school["nces_school_id"], school_year))
                if not sc or not sc["scoreable"]:
                    continue
                total += 1
                if sc["safety_score"] is not None:
                    ranked.append(sc["safety_score"])
            ranked.sort()
            cached = (total, ranked)
            self._rank_by_district[key] = cached

        total, ranked = cached
        if not total:
            return None
        upto = bisect.bisect_right(ranked, safety_score)
        same = upto - bisect.bisect_left(ranked, safety_score)
        return {"rank": len(ranked) - upto + 1, "total": total, "tied": same > 1}

    def report(self, nces_school_id: str) -> dict | None:
        """Identical output to get_school_report(conn, nces_school_id)."""
        school = self.schools.get(nces_school_id)
        if school is None:
            return None

        scores = self.scores.get(nces_school_id)
        school_year = scores["school_year"] if scores else None
        enrollment = self.enrollment.get((nces_school_id, school_year)) if school_year else None

        mix = {"serious": 0, "moderate": 0, "minor": 0}
        rows = []
        district_avg = state_avg = None

        if school_year:
            counts = self.incidents.get((nces_school_id, school_year), {})
            tier_key = {3: "serious", 2: "moderate", 1: "minor"}
            for cat in self.categories:
                count, count_status = counts.get(cat["category_code"], (None, None))
                tier = cat["severity_tier"]
                bucket = tier_key.get(tier)
                if bucket:
                    mix[bucket] += count or 0
                if tier >= 1:
                    rows.append(
                        {
                            "code": cat["category_code"],
                            "label": cat["label"],
                            "count": count,
                            "count_status": count_status,
                            "tier": bucket,
                        }
                    )
            district_avg = self.district_avg.get((school["nces_lea_id"], school_year))
            state_avg = self.state_avg.get((school["state"], school_year))

        peers = []
        district_rank = None
        if school_year:
            peers = self._district_peers(nces_school_id, school["nces_lea_id"], school_year)
            if scores and scores.get("scoreable") and scores.get("safety_score") is not None:
                district_rank = self._district_rank(
                    school["nces_lea_id"], school_year, scores["safety_score"]
                )

        per_k = []
        if scores and scores.get("serious_per_1k") is not None:
            per_k.append({"name": "This school", "value": round(scores["serious_per_1k"], 1)})
        if district_avg is not None:
            per_k.append({"name": "District avg", "value": round(district_avg, 1)})
        if state_avg is not None:
            per_k.append({"name": "State avg", "value": round(state_avg, 1)})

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
            "enrollment": enrollment,
            "school_year": school_year,
            "safety_score": scores["safety_score"] if scores else None,
            "transparency_grade": scores["transparency_grade"] if scores else None,
            "scoreable": bool(scores["scoreable"]) if scores else False,
            # Must match get_school_report field-for-field — this cache is what
            # the static-page generator actually reads, so a field missing here
            # (and not there) silently degrades all ~102K generated pages while
            # the API looks fine. test_queries_cache.py enforces the equality.
            "expected_incidents": scores["expected_incidents"] if scores else None,
            "flags": scores["flags"] if scores else None,
            "mix": mix,
            "perK": per_k,
            "rows": rows,
            "trend": self.trend.get(nces_school_id, []),
            "peers": peers,
            "district_rank": district_rank,
            "verdict": build_verdict(scores, district_avg, state_avg),
        }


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
    score — see pipeline/rankings.py and docs/ARCHITECTURE.md for the rationale."""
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
    scored = conn.execute("SELECT COUNT(*) FROM scores WHERE scoreable = 1").fetchone()[0]
    insufficient = conn.execute("SELECT COUNT(*) FROM scores WHERE scoreable = 0").fetchone()[0]
    incidents = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    return {
        "schools": schools,
        "scored_schools": scored,
        "insufficient_data_schools": insufficient,
        "incident_rows": incidents,
    }
