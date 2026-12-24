import pandas as pd
import pytest

from school_safety_db.pipeline.rankings import (
    compute_all_rankings,
    compute_city_rankings,
    compute_district_rankings,
    compute_state_rankings,
)


# Three fictional districts in the same state with known relative rates —
# district A is clearly safest (lowest serious_per_1k), C is clearly least
# safe. Each has >= 5 scoreable schools so all are rankable at the default
# threshold.
def _synthetic_schools():
    rows = []
    specs = [
        ("LEA_A", "District A", "Alpha City", 1.0, 6),  # safest
        ("LEA_B", "District B", "Beta City", 5.0, 6),  # middle
        ("LEA_C", "District C", "Gamma City", 20.0, 6),  # least safe
    ]
    i = 0
    for lea_id, district_name, city, rate, n in specs:
        for _ in range(n):
            i += 1
            rows.append(
                {
                    "nces_school_id": f"{i:012d}",
                    "nces_lea_id": lea_id,
                    "district_name": district_name,
                    "state": "TX",
                    "city": city,
                    "serious_per_1k": rate,
                    "scoreable": 1,
                }
            )
    return pd.DataFrame(rows)


def test_district_percentile_orders_by_raw_rate_not_school_score():
    df = _synthetic_schools()
    out = compute_district_rankings(df, "2021-22", min_scoreable=5)

    by_key = out.set_index("geo_key")
    assert by_key.loc["LEA_A", "percentile_rank"] > by_key.loc["LEA_B", "percentile_rank"]
    assert by_key.loc["LEA_B", "percentile_rank"] > by_key.loc["LEA_C", "percentile_rank"]
    assert by_key.loc["LEA_A", "rankable"]
    # avg_serious_per_1k must be the raw rate we fed in, not some transform of it
    assert by_key.loc["LEA_A", "avg_serious_per_1k"] == pytest.approx(1.0)


def test_state_rankings_never_average_safety_score_column():
    """Regression guard for the core pitfall: this module must never touch a
    `safety_score` column at all — only `serious_per_1k`. If a future edit
    accidentally starts feeding it school-level safety_score, this input
    frame (which never had that column) would raise a KeyError first, but as
    an explicit assertion: confirm the output's rate matches a plain mean of
    the raw input rate, not a percentile-of-percentiles artifact.
    """
    df = _synthetic_schools()
    assert "safety_score" not in df.columns  # this function must not need it
    out = compute_state_rankings(df, "2021-22", min_scoreable=5)
    row = out[out["state"] == "TX"].iloc[0]
    expected_mean = df["serious_per_1k"].mean()
    assert row["avg_serious_per_1k"] == pytest.approx(expected_mean)


def test_min_scoreable_boundary_flips_rankable():
    df = _synthetic_schools()
    # LEA_A has exactly 6 scoreable schools; drop one to land exactly at 5.
    first_a_idx = df[df["nces_lea_id"] == "LEA_A"].index[0]
    df_at_5 = df.drop(index=first_a_idx)
    out = compute_district_rankings(df_at_5, "2021-22", min_scoreable=5)
    by_key = out.set_index("geo_key")
    assert by_key.loc["LEA_A", "n_scoreable"] == 5
    assert by_key.loc["LEA_A", "rankable"]  # >= threshold

    out_at_6 = compute_district_rankings(df_at_5, "2021-22", min_scoreable=6)
    by_key_6 = out_at_6.set_index("geo_key")
    assert not by_key_6.loc["LEA_A", "rankable"]  # now below threshold
    assert pd.isna(by_key_6.loc["LEA_A", "percentile_rank"])  # never scored below threshold


def test_city_grouping_normalizes_case_and_keys_on_state():
    rows = []
    # Same city, inconsistent casing, same state -> must collapse to one group.
    for i, (city, rate) in enumerate(
        [
            ("Springfield", 2.0),
            ("SPRINGFIELD", 2.0),
            ("springfield", 2.0),
            ("Springfield", 2.0),
            ("Springfield", 2.0),
        ]
    ):
        rows.append(
            {
                "nces_school_id": f"{i:012d}",
                "nces_lea_id": "LEA_X",
                "district_name": "X",
                "state": "IL",
                "city": city,
                "serious_per_1k": rate,
                "scoreable": 1,
            }
        )
    # A same-named city in a DIFFERENT state must NOT be merged in.
    rows.append(
        {
            "nces_school_id": "999999999999",
            "nces_lea_id": "LEA_Y",
            "district_name": "Y",
            "state": "MO",
            "city": "Springfield",
            "serious_per_1k": 99.0,
            "scoreable": 1,
        }
    )
    df = pd.DataFrame(rows)
    out = compute_city_rankings(df, "2021-22", zhvi_df=None, min_scoreable=5)

    il_row = out[(out["state"] == "IL") & (out["geo_key"] == "SPRINGFIELD")]
    assert len(il_row) == 1
    assert il_row.iloc[0]["n_schools"] == 5

    mo_row = out[(out["state"] == "MO") & (out["geo_key"] == "SPRINGFIELD")]
    assert len(mo_row) == 1
    assert mo_row.iloc[0]["n_schools"] == 1


def test_affordability_percentile_higher_means_cheaper():
    """Regression guard for the inversion bug caught during planning: the
    cheapest city must get the HIGHEST affordability_percentile, not the
    lowest.
    """
    rows = []
    for i, (city, rate) in enumerate([("Cheapville", 1.0), ("Midtown", 1.0), ("Pricyburg", 1.0)]):
        for j in range(5):
            rows.append(
                {
                    "nces_school_id": f"{i}{j:011d}",
                    "nces_lea_id": f"LEA_{i}",
                    "district_name": city,
                    "state": "OH",
                    "city": city,
                    "serious_per_1k": rate,
                    "scoreable": 1,
                }
            )
    df = pd.DataFrame(rows)

    zhvi_df = pd.DataFrame(
        [
            {"state": "OH", "city_norm": "CHEAPVILLE", "zhvi_latest": 80_000.0, "zhvi_month": "2026-06-30"},
            {"state": "OH", "city_norm": "MIDTOWN", "zhvi_latest": 250_000.0, "zhvi_month": "2026-06-30"},
            {"state": "OH", "city_norm": "PRICYBURG", "zhvi_latest": 900_000.0, "zhvi_month": "2026-06-30"},
        ]
    )

    out = compute_city_rankings(df, "2021-22", zhvi_df, min_scoreable=5).set_index("geo_key")
    assert out.loc["CHEAPVILLE", "affordability_percentile"] > out.loc["MIDTOWN", "affordability_percentile"]
    assert out.loc["MIDTOWN", "affordability_percentile"] > out.loc["PRICYBURG", "affordability_percentile"]


def test_compute_all_rankings_match_rate_never_exceeds_100_percent(conn):
    """End-to-end regression test: an earlier version divided 'all cities
    with a zhvi match' (any rankable status) by 'rankable cities' — two
    different populations — which could read over 100%. match_rate must be
    scoped to the rankable subset on both sides of the ratio.
    """
    from school_safety_db.pipeline import ccd

    schools = []
    for i in range(6):  # 6 scoreable schools in one rankable, zhvi-matched city
        schools.append(
            {
                "nces_school_id": f"{i:012d}",
                "nces_lea_id": "LEA_M",
                "name": f"School {i}",
                "district_name": "Matched District",
                "state": "OH",
                "city": "Metroville",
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
        )
    for i in range(2):  # 2 scoreable schools -> below the rankable threshold
        schools.append(
            {
                "nces_school_id": f"9{i:011d}",
                "nces_lea_id": "LEA_S",
                "name": f"Small {i}",
                "district_name": "Small District",
                "state": "OH",
                "city": "Tinytown",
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
        )
    ccd.upsert_schools(conn, schools)

    for s in schools:
        conn.execute(
            "INSERT INTO scores (nces_school_id, school_year, serious_per_1k, scoreable, method_version) "
            "VALUES (?, '2021-22', 2.0, 1, 'test')",
            (s["nces_school_id"],),
        )
    conn.execute(
        "INSERT INTO home_values_zhvi (region_id, city_raw, city_norm, state, zhvi_latest, zhvi_month) "
        "VALUES (1, 'Metroville', 'METROVILLE', 'OH', 300000, '2026-06-30')"
    )
    conn.commit()

    result = compute_all_rankings(conn, "2021-22", min_scoreable=5)
    z = result["zhvi_match"]
    assert z["match_rate"] <= 100.0
    assert z["total_rankable_cities"] == 1  # only Metroville clears the threshold
    assert z["matched"] == 1
    assert z["match_rate"] == pytest.approx(100.0)


def test_rankings_page_describes_reports_not_safety():
    """The page ranks what schools reported. Its heading must not promise more,
    and the rate has to be shown because rounded percentiles repeat."""
    from school_safety_db.pipeline import seo_pages

    row = {
        "state": "NV",
        "display_name": "NV",
        "geo_key": "",
        "percentile_rank": 96.2,
        "avg_serious_per_1k": 2.254,
        "n_scoreable": 25,
        "n_schools": 843,
        "zhvi_latest": None,
    }
    page = seo_pages.render_rankings_page("states", None, [row], "2021-22")

    assert "<h1>Lowest reported serious-incident rates: states in the United States</h1>" in page
    assert "<h1>Safest" not in page
    assert "we can verify" not in page
    assert "SERIOUS PER 1,000" in page and ">2.25</td>" in page
