import pytest

from school_safety_db.pipeline import ccd


def _seed_one_school(get_conn):
    conn = get_conn()
    ccd.upsert_schools(
        conn,
        [
            {
                "nces_school_id": "010000100001",
                "nces_lea_id": "0100001",
                "name": "Lakeview High",
                "district_name": "Test District",
                "state": "FL",
                "city": "Tampa",
                "address": None,
                "zip": None,
                "latitude": None,
                "longitude": None,
                "grade_low": "09",
                "grade_high": "12",
                "school_type": "Regular",
                "is_charter": False,
                "is_magnet": False,
            }
        ],
    )
    ccd.upsert_school_years(
        conn, [{"nces_school_id": "010000100001", "school_year": "2021-22", "enrollment": 1000}]
    )
    conn.execute(
        "INSERT INTO scores (nces_school_id, school_year, serious_per_1k, moderate_per_1k, "
        "total_incidents, serious_share, safety_score, transparency_grade, scoreable, flags, method_version) "
        "VALUES ('010000100001', '2021-22', 2.0, 5.0, 20, 0.1, 80.0, 'A', 1, '', '0.1.0')"
    )
    conn.commit()
    conn.close()


def test_stats_empty_db(api_client):
    client, _ = api_client
    resp = client.get("/api/stats")
    assert resp.status_code == 200
    assert resp.json() == {
        "schools": 0,
        "scored_schools": 0,
        "insufficient_data_schools": 0,
        "incident_rows": 0,
    }


def test_school_not_found_returns_404(api_client):
    client, _ = api_client
    resp = client.get("/api/schools/000000000000")
    assert resp.status_code == 404


def test_search_and_get_school(api_client):
    client, get_conn = api_client
    _seed_one_school(get_conn)

    search_resp = client.get("/api/schools/search", params={"q": "Lakeview"})
    assert search_resp.status_code == 200
    results = search_resp.json()["results"]
    assert len(results) == 1
    assert results[0]["nces_school_id"] == "010000100001"

    detail_resp = client.get("/api/schools/010000100001")
    assert detail_resp.status_code == 200
    body = detail_resp.json()
    assert body["safety_score"] == 80.0
    assert body["scoreable"] is True
    assert body["name"] == "Lakeview High"


def _seed_washoe_district(get_conn, n_filler=40):
    """A district large enough that alphabetical order + a page cap hides the
    school you searched for — the bug this guards against: searching the
    district name returned only the first N schools alphabetically, and
    SILVER LAKE ELEMENTARY (late in the alphabet) looked like it didn't exist.
    """
    conn = get_conn()
    rows = [
        {
            "nces_school_id": "320048000367",
            "nces_lea_id": "3200480",
            "name": "SILVER LAKE ELEMENTARY",
            "district_name": "WASHOE COUNTY SCHOOL DISTRICT",
            "state": "NV",
            "city": "RENO",
            "address": None,
            "zip": None,
            "latitude": None,
            "longitude": None,
            "grade_low": "PK",
            "grade_high": "05",
            "school_type": "Regular",
            "is_charter": False,
            "is_magnet": False,
        }
    ]
    # Filler names all sort before "SILVER LAKE ELEMENTARY".
    for i in range(n_filler):
        rows.append(
            {
                "nces_school_id": f"3200480{i:05d}",
                "nces_lea_id": "3200480",
                "name": f"ACADEMY {i:03d}",
                "district_name": "WASHOE COUNTY SCHOOL DISTRICT",
                "state": "NV",
                "city": "RENO",
                "address": None,
                "zip": None,
                "latitude": None,
                "longitude": None,
                "grade_low": "KG",
                "grade_high": "05",
                "school_type": "Regular",
                "is_charter": False,
                "is_magnet": False,
            }
        )
    ccd.upsert_schools(conn, rows)
    conn.commit()
    conn.close()
    return len(rows)


def test_district_search_reports_total_and_paginates(api_client):
    client, get_conn = api_client
    n = _seed_washoe_district(get_conn)

    resp = client.get("/api/schools/search", params={"q": "Washoe County", "limit": 25})
    body = resp.json()

    # The count must reflect every match, not just the page — otherwise the UI
    # renders a truncated list as if it were complete.
    assert body["total"] == n
    assert len(body["results"]) == 25
    assert body["has_more"] is True

    page2 = client.get("/api/schools/search", params={"q": "Washoe County", "limit": 25, "offset": 25}).json()
    ids = [r["nces_school_id"] for r in body["results"] + page2["results"]]
    assert len(ids) == len(set(ids)), "pages must not overlap"
    assert "320048000367" in ids, "target school must be reachable by paging"


def test_search_finds_school_by_name_and_city_tokens(api_client):
    client, get_conn = api_client
    _seed_washoe_district(get_conn)

    # No single column contains this whole string — the old single-LIKE
    # search returned zero results for it.
    for q in [
        "silver lake elementary reno",
        "Silver Lake Elementary, Reno",
        "silver lake elementary nevada",
        "reno silver lake",
    ]:
        results = client.get("/api/schools/search", params={"q": q}).json()["results"]
        assert [r["nces_school_id"] for r in results][:1] == ["320048000367"], q


def test_search_ranks_name_match_above_district_match(api_client):
    client, get_conn = api_client
    _seed_washoe_district(get_conn)

    body = client.get("/api/schools/search", params={"q": "Silver Lake Elementary"}).json()
    assert body["results"][0]["nces_school_id"] == "320048000367"


def test_search_state_filter_still_applies(api_client):
    client, get_conn = api_client
    _seed_washoe_district(get_conn)
    _seed_one_school(get_conn)  # Lakeview High, FL

    body = client.get("/api/schools/search", params={"q": "Lakeview", "state": "NV"}).json()
    assert body["results"] == []
    assert body["total"] == 0


def _seed_levels_and_scores(get_conn):
    """Four schools in one district spanning grade levels, with scores, so
    level filtering and safety sorting can be asserted independently.
    """
    conn = get_conn()
    spec = [
        # (id, name, grade_low, grade_high, score, scoreable, lat, lng)
        ("320048000001", "ALPHA ELEM", "PK", "05", 20.0, 1, 39.5, -119.8),
        ("320048000002", "BRAVO MIDDLE", "06", "08", 80.0, 1, 39.6, -119.9),
        ("320048000003", "CHARLIE HIGH", "09", "12", 50.0, 1, None, None),
        ("320048000004", "DELTA K12", "KG", "12", None, 0, 39.7, -119.7),
        ("320048000005", "ECHO UNGRADED", "UG", "UG", 90.0, 1, 39.8, -119.6),
    ]
    ccd.upsert_schools(
        conn,
        [
            {
                "nces_school_id": i,
                "nces_lea_id": "3200480",
                "name": n,
                "district_name": "TESTVILLE DISTRICT",
                "state": "NV",
                "city": "TESTVILLE",
                "address": None,
                "zip": None,
                "latitude": lat,
                "longitude": lng,
                "grade_low": lo,
                "grade_high": hi,
                "school_type": "Regular",
                "is_charter": False,
                "is_magnet": False,
            }
            for i, n, lo, hi, _s, _sc, lat, lng in spec
        ],
    )
    for i, _n, _lo, _hi, score, scoreable, _lat, _lng in spec:
        conn.execute(
            "INSERT INTO scores (nces_school_id, school_year, safety_score, "
            "transparency_grade, scoreable, method_version) VALUES (?, '2021-22', ?, 'A', ?, '0.2.0')",
            (i, score, scoreable),
        )
    conn.commit()
    conn.close()


def _ids(body):
    return [r["nces_school_id"] for r in body["results"]]


def test_level_filter_uses_serves_this_level_semantics(api_client):
    client, get_conn = api_client
    _seed_levels_and_scores(get_conn)

    def ids_for(level):
        return set(_ids(client.get("/api/schools/search", params={"q": "Testville", "level": level}).json()))

    # DELTA K12 spans all three, so it must appear under every filter — the
    # point of "serves this level" over one-bucket-per-school.
    assert ids_for("elementary") == {"320048000001", "320048000004"}
    assert ids_for("middle") == {"320048000002", "320048000004"}
    assert ids_for("high") == {"320048000003", "320048000004"}

    # Ungraded has no meaningful span; it must not be guessed into a level.
    assert "320048000005" not in ids_for("elementary") | ids_for("middle") | ids_for("high")


@pytest.mark.parametrize(
    "path,params,field",
    [
        ("/api/schools/search", {"level": "bogus"}, "level"),
        ("/api/schools/search", {"sort": "bogus"}, "sort"),
        ("/api/schools/search", {"limit": 101}, "limit"),
        ("/api/schools/search", {"limit": 0}, "limit"),
        ("/api/schools/search", {"offset": -1}, "offset"),
        ("/api/schools/search", {"state": "Nevada"}, "state"),
        ("/api/schools/search", {"state": "N1"}, "state"),
        ("/api/schools/search", {"q": "x" * 101}, "q"),
        ("/api/schools/search", {"limit": "ten"}, "limit"),
        ("/api/schools/search/map", {"level": "bogus"}, "level"),
        ("/api/schools/search/map", {"state": "NEV"}, "state"),
        ("/api/rankings", {"level": "planet"}, "level"),
        ("/api/rankings", {"order": "worst"}, "order"),
        ("/api/rankings", {"limit": 201}, "limit"),
        ("/api/rankings", {"school_year": "2021"}, "school_year"),
        ("/api/rankings/affordable-safe", {"price_percentile_max": 0}, "price_percentile_max"),
        ("/api/rankings/affordable-safe", {"price_percentile_max": 101}, "price_percentile_max"),
        ("/api/rankings/affordable-safe", {"limit": 101}, "limit"),
    ],
)
def test_invalid_query_params_return_422_naming_the_field(api_client, path, params, field):
    """A bad value is rejected with the parameter named, never silently
    replaced by a default (which hides client bugs) or passed to SQL."""
    client, _ = api_client
    resp = client.get(path, params=params)
    assert resp.status_code == 422
    assert [e["loc"] for e in resp.json()["detail"]] == [["query", field]]


def test_boundary_values_are_accepted(api_client):
    client, get_conn = api_client
    _seed_levels_and_scores(get_conn)
    ok = client.get("/api/schools/search", params={"limit": 100, "offset": 0, "state": "nv", "sort": "name"})
    assert ok.status_code == 200
    assert ok.json()["limit"] == 100
    assert client.get("/api/rankings", params={"limit": 200, "school_year": "2021-22"}).status_code == 200


def test_health_reports_database_and_row_counts(api_client):
    client, get_conn = api_client
    _seed_one_school(get_conn)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["database"] == "ok"
    assert body["counts"]["schools"] == 1
    assert body["counts"]["scored_schools"] == 1


def test_health_is_503_when_the_database_is_unusable(api_client, monkeypatch):
    import sqlite3

    from school_safety_db.web import api

    def broken():
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(api, "get_conn", broken)
    client, _ = api_client
    resp = client.get("/api/health")
    assert resp.status_code == 503
    assert resp.json() == {"status": "unavailable", "database": "unreachable", "error": "OperationalError"}


def test_every_request_is_logged_with_method_path_status_and_latency(api_client, caplog):
    import logging
    import re

    client, _ = api_client
    # at_level(logger=...) attaches caplog's handler to this non-propagating logger.
    with caplog.at_level(logging.INFO, logger="school_safety_db.access"):
        client.get("/api/schools/search", params={"q": "secret search", "limit": 5})
        client.get("/api/schools/000000000000")
        client.get("/api/schools/search", params={"limit": 999})
    lines = [r.getMessage() for r in caplog.records if r.name == "school_safety_db.access"]
    assert len(lines) == 3
    assert re.fullmatch(r"GET /api/schools/search 200 \d+\.\dms", lines[0])
    assert re.fullmatch(r"GET /api/schools/000000000000 404 \d+\.\dms", lines[1])
    assert re.fullmatch(r"GET /api/schools/search 422 \d+\.\dms", lines[2])
    assert "secret" not in "".join(lines)  # query strings stay out of the log


def test_openapi_docs_are_served(api_client):
    client, _ = api_client
    assert client.get("/docs").status_code == 200
    spec = client.get("/openapi.json").json()
    assert "/api/health" in spec["paths"]
    limit = next(p for p in spec["paths"]["/api/schools/search"]["get"]["parameters"] if p["name"] == "limit")
    assert limit["schema"]["maximum"] == 100


def test_sort_by_safety_puts_unscored_last_in_both_directions(api_client):
    client, get_conn = api_client
    _seed_levels_and_scores(get_conn)

    safest = _ids(client.get("/api/schools/search", params={"q": "Testville", "sort": "safest"}).json())
    least = _ids(client.get("/api/schools/search", params={"q": "Testville", "sort": "least_safe"}).json())

    assert safest[:4] == ["320048000005", "320048000002", "320048000003", "320048000001"]
    assert least[:4] == ["320048000001", "320048000003", "320048000002", "320048000005"]
    # DELTA K12 is scoreable=0 — it must not lead "least safe first".
    assert safest[-1] == "320048000004"
    assert least[-1] == "320048000004"


def test_map_returns_all_matches_not_just_a_page(api_client):
    client, get_conn = api_client
    n = _seed_washoe_district(get_conn, n_filler=120)  # > one 50-row page

    body = client.get("/api/schools/search/map", params={"q": "Washoe County"}).json()
    assert body["total"] == n
    assert len(body["markers"]) == body["plotted"]
    assert body["truncated"] is False


def test_map_reports_schools_it_cannot_plot(api_client):
    client, get_conn = api_client
    _seed_levels_and_scores(get_conn)

    body = client.get("/api/schools/search/map", params={"q": "Testville"}).json()
    # CHARLIE HIGH has no coordinates: counted in total, absent from markers.
    assert body["total"] == 5
    assert body["plotted"] == 4
    assert "320048000003" not in [m["nces_school_id"] for m in body["markers"]]


def test_map_respects_level_filter(api_client):
    client, get_conn = api_client
    _seed_levels_and_scores(get_conn)

    body = client.get("/api/schools/search/map", params={"q": "Testville", "level": "elementary"}).json()
    assert {m["nces_school_id"] for m in body["markers"]} == {"320048000001", "320048000004"}


def test_map_truncates_at_cap_and_says_so(api_client):
    client, get_conn = api_client
    from school_safety_db.web import queries

    _seed_washoe_district(get_conn, n_filler=30)
    conn = get_conn()
    conn.execute("UPDATE schools SET latitude=39.5, longitude=-119.8")
    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    body = queries.search_schools_map(conn, "Washoe County", None, None, cap=10)
    conn.close()

    assert body["truncated"] is True
    assert body["plotted"] == 10
    assert body["total"] == total


def _seed_geo_rankings(get_conn):
    conn = get_conn()
    rows = [
        # (level, state, geo_key, display_name, n_schools, n_scoreable, avg_rate, percentile, rankable, zhvi, aff_pct)
        ("city", "TX", "HOUSTON", "Houston", 800, 688, 4.0, 90.0, 1, 250000.0, 60.0),
        ("city", "TX", "AUSTIN", "Austin", 300, 250, 8.0, 40.0, 1, 500000.0, 20.0),
        ("city", "TX", "TINYTOWN", "Tinytown", 2, 2, 1.0, 99.0, 0, 90000.0, 95.0),  # below threshold
        ("city", "OH", "CHEAPSAFE", "Cheapsafe", 10, 8, 2.0, 95.0, 1, 80000.0, 98.0),
        ("state", "TX", "", "TX", 1100, 950, 6.0, 70.0, 1, None, None),
    ]
    for (
        level,
        state,
        geo_key,
        display_name,
        n_schools,
        n_scoreable,
        avg_rate,
        pct,
        rankable,
        zhvi,
        aff_pct,
    ) in rows:
        conn.execute(
            "INSERT INTO geo_rankings (level, school_year, state, geo_key, display_name, "
            "n_schools, n_scoreable, avg_serious_per_1k, percentile_rank, rankable, "
            "zhvi_latest, zhvi_month, affordability_percentile, method_version) "
            "VALUES (?, '2021-22', ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026-06-30', ?, 'rankings-0.1.0')",
            (
                level,
                state,
                geo_key,
                display_name,
                n_schools,
                n_scoreable,
                avg_rate,
                pct,
                rankable,
                zhvi,
                aff_pct,
            ),
        )
    conn.commit()
    conn.close()


def test_rankings_never_returns_unrankable_rows(api_client):
    client, get_conn = api_client
    _seed_geo_rankings(get_conn)

    resp = client.get("/api/rankings", params={"level": "city", "state": "TX"})
    assert resp.status_code == 200
    body = resp.json()
    names = [r["display_name"] for r in body["results"]]
    assert "Tinytown" not in names  # rankable=0, must never appear
    assert names == ["Houston", "Austin"]  # ordered safest-first by default
    assert body["results"][0]["rank"] == 1


def test_rankings_least_safe_order_reverses(api_client):
    client, get_conn = api_client
    _seed_geo_rankings(get_conn)

    resp = client.get("/api/rankings", params={"level": "city", "state": "TX", "order": "least_safe"})
    names = [r["display_name"] for r in resp.json()["results"]]
    assert names == ["Austin", "Houston"]


def test_affordable_safe_filters_by_price_band_and_sorts_by_safety(api_client):
    client, get_conn = api_client
    _seed_geo_rankings(get_conn)

    # Cheapest 25% band: Cheapsafe (98th pct affordability) and Tinytown (95th,
    # but not rankable) qualify by price; Houston (60th) and Austin (20th) don't.
    resp = client.get("/api/rankings/affordable-safe", params={"price_percentile_max": 25})
    assert resp.status_code == 200
    names = [r["display_name"] for r in resp.json()["results"]]
    assert names == ["Cheapsafe"]  # Tinytown excluded for being unrankable


def test_non_scoreable_school_never_returns_a_fabricated_score(api_client):
    client, get_conn = api_client
    conn = get_conn()
    ccd.upsert_schools(
        conn,
        [
            {
                "nces_school_id": "020000200001",
                "nces_lea_id": "0200002",
                "name": "Silent High",
                "district_name": "Bayfront Unified",
                "state": "FL",
                "city": "Tampa",
                "address": None,
                "zip": None,
                "latitude": None,
                "longitude": None,
                "grade_low": "09",
                "grade_high": "12",
                "school_type": "Regular",
                "is_charter": False,
                "is_magnet": False,
            }
        ],
    )
    conn.execute(
        "INSERT INTO scores (nces_school_id, school_year, serious_per_1k, moderate_per_1k, "
        "total_incidents, serious_share, safety_score, transparency_grade, scoreable, flags, method_version) "
        "VALUES ('020000200001', '2021-22', 0.0, 0.0, 0, NULL, NULL, 'F', 0, 'insufficient_data', '0.1.0')"
    )
    conn.commit()
    conn.close()

    resp = client.get("/api/schools/020000200001")
    assert resp.status_code == 200
    body = resp.json()
    assert body["safety_score"] is None
    assert body["scoreable"] is False
    # The verdict must explain the absence rather than leaving a blank where a
    # score would be. Wording changed at METHOD_VERSION 1.0.0 — it now
    # describes the record ("reported almost nothing", "doesn't publish a
    # score") instead of asserting "non-reporting", which is a claim about the
    # school that the data can't support for any individual case.
    assert "score" in body["verdict"].lower()
    assert not body["verdict"].startswith("Serious incidents run")
