import pandas as pd

from school_safety_db.pipeline import loader


def test_load_incidents_skips_orphan_school_ids(tmp_path, seeded_schools):
    csv_path = tmp_path / "incidents.csv"
    pd.DataFrame(
        [
            {
                "nces_school_id": "010000100001",
                "school_year": "2021-22",
                "source_id": "CRDC",
                "category_code": "BULLYING",
                "count": 15,
                "count_status": "reported",
                "source_field": "TOT_HBREPORTED",
            },
            {
                # not in schools table — simulates a closed/renamed school
                "nces_school_id": "999999999999",
                "school_year": "2021-22",
                "source_id": "CRDC",
                "category_code": "BULLYING",
                "count": 3,
                "count_status": "reported",
                "source_field": "TOT_HBREPORTED",
            },
        ]
    ).to_csv(csv_path, index=False)

    result = loader.load_incidents(seeded_schools, str(csv_path))

    assert result["loaded"] == 1
    assert result["skipped_orphans"] == 1
    assert "999999999999" in result["orphan_ids"]

    row = seeded_schools.execute(
        "SELECT count FROM incidents WHERE nces_school_id = '010000100001'"
    ).fetchone()
    assert row["count"] == 15


def test_load_incidents_upsert_replaces_existing_count(tmp_path, seeded_schools):
    csv_path = tmp_path / "incidents.csv"
    row = {
        "nces_school_id": "010000100001",
        "school_year": "2021-22",
        "source_id": "CRDC",
        "category_code": "BULLYING",
        "count": 15,
        "count_status": "reported",
        "source_field": "TOT_HBREPORTED",
    }
    pd.DataFrame([row]).to_csv(csv_path, index=False)
    loader.load_incidents(seeded_schools, str(csv_path))

    row["count"] = 30
    pd.DataFrame([row]).to_csv(csv_path, index=False)
    loader.load_incidents(seeded_schools, str(csv_path))

    count = seeded_schools.execute(
        "SELECT COUNT(*) FROM incidents WHERE nces_school_id = '010000100001'"
    ).fetchone()[0]
    value = seeded_schools.execute(
        "SELECT count FROM incidents WHERE nces_school_id = '010000100001'"
    ).fetchone()["count"]
    assert count == 1  # upsert, not a duplicate row
    assert value == 30


def test_load_scores_upsert(tmp_path, seeded_schools):
    csv_path = tmp_path / "scores.csv"
    pd.DataFrame(
        [
            {
                "nces_school_id": "010000100001",
                "school_year": "2021-22",
                "enrollment": 1000,
                "n_serious": 2,
                "n_moderate": 5,
                "n_minor": 15,
                "serious_share": 0.09,
                "serious_per_1k": 2.0,
                "moderate_per_1k": 5.0,
                "safety_score": 80.0,
                "transparency_grade": "A",
                "scoreable": True,
                "flags": "",
                "method_version": "0.1.0",
            }
        ]
    ).to_csv(csv_path, index=False)

    result = loader.load_scores(seeded_schools, str(csv_path))
    assert result["loaded"] == 1

    row = seeded_schools.execute(
        "SELECT safety_score, scoreable, total_incidents FROM scores WHERE nces_school_id = '010000100001'"
    ).fetchone()
    assert row["safety_score"] == 80.0
    assert row["scoreable"] == 1
    assert row["total_incidents"] == 22
