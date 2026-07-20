from school_safety_db.pipeline import ccd


def _seed_one_school(get_conn):
    conn = get_conn()
    ccd.upsert_schools(conn, [{
        "nces_school_id": "010000100001", "nces_lea_id": "0100001", "name": "Lakeview High",
        "district_name": "Test District", "state": "FL", "city": "Tampa", "address": None,
        "zip": None, "latitude": None, "longitude": None, "grade_low": "09", "grade_high": "12",
        "school_type": "Regular", "is_charter": False, "is_magnet": False,
    }])
    ccd.upsert_school_years(conn, [
        {"nces_school_id": "010000100001", "school_year": "2021-22", "enrollment": 1000}
    ])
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
        "schools": 0, "scored_schools": 0, "insufficient_data_schools": 0, "incident_rows": 0,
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
    for level, state, geo_key, display_name, n_schools, n_scoreable, avg_rate, pct, rankable, zhvi, aff_pct in rows:
        conn.execute(
            "INSERT INTO geo_rankings (level, school_year, state, geo_key, display_name, "
            "n_schools, n_scoreable, avg_serious_per_1k, percentile_rank, rankable, "
            "zhvi_latest, zhvi_month, affordability_percentile, method_version) "
            "VALUES (?, '2021-22', ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026-06-30', ?, 'rankings-0.1.0')",
            (level, state, geo_key, display_name, n_schools, n_scoreable, avg_rate, pct, rankable, zhvi, aff_pct),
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


def test_rankings_invalid_level_returns_400(api_client):
    client, _ = api_client
    resp = client.get("/api/rankings", params={"level": "planet"})
    assert resp.status_code == 400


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
    ccd.upsert_schools(conn, [{
        "nces_school_id": "020000200001", "nces_lea_id": "0200002", "name": "Silent High",
        "district_name": "Bayfront Unified", "state": "FL", "city": "Tampa", "address": None,
        "zip": None, "latitude": None, "longitude": None, "grade_low": "09", "grade_high": "12",
        "school_type": "Regular", "is_charter": False, "is_magnet": False,
    }])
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
    assert "non-reporting" in body["verdict"] or "insufficient" in body["verdict"].lower()
