from school_safety_db.pipeline import geocode


def test_upsert_geocodes_only_updates_known_schools(seeded_schools):
    conn = seeded_schools
    rows = [
        {"nces_school_id": "010000100001", "latitude": 27.9, "longitude": -82.5},
        {"nces_school_id": "999999999999", "latitude": 0.0, "longitude": 0.0},  # not in our DB
    ]
    result = geocode.upsert_geocodes(conn, rows)

    assert result == {"fetched": 2, "matched": 1, "unmatched": 1}

    row = conn.execute(
        "SELECT latitude, longitude FROM schools WHERE nces_school_id = '010000100001'"
    ).fetchone()
    assert row["latitude"] == 27.9
    assert row["longitude"] == -82.5

    # Unknown school ID must not have been inserted as a bare row.
    count = conn.execute(
        "SELECT COUNT(*) FROM schools WHERE nces_school_id = '999999999999'"
    ).fetchone()[0]
    assert count == 0
