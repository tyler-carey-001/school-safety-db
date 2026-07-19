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
