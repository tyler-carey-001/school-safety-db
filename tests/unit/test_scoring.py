"""Tests for pipeline/scoring.py — the database-driven scoring path.

Phase 0 is a pure refactor: scoring moved out of the CRDC parser and into a
module that reads SQLite, with NO method change. These tests exist to prove
that, so that when METHOD_VERSION 1.0.0 changes the formulas, any diff is
known to come from the new method and not from the move.

The parity tests below drive `crdc_process.compute_scores` and
`scoring.compute_scores` from the same inputs and require identical output.
"""

import numpy as np
import pandas as pd
import pytest

from school_safety_db.pipeline import crdc_process, scoring

YEAR = "2021-22"


def make_wide(rows: list[dict]) -> pd.DataFrame:
    """Wide frame in the shape normalize() emits: COMBOKEY + one col per category."""
    base = {cat: np.nan for cat in crdc_process.SEVERITY}
    return pd.DataFrame([{**base, **r} for r in rows])


def legacy_df_for(wide: pd.DataFrame) -> pd.DataFrame:
    """The raw-CRDC frame the legacy scorer reads enrollment out of.

    Real 2021-22 splits enrollment across TOT_ENR_M/F/X and the legacy code
    sums all matched columns, so the parity fixture has to split it too — a
    single TOT_ENR column would not exercise the same path.
    """
    enr = wide["enrollment"].fillna(0)
    return pd.DataFrame({
        "COMBOKEY": wide["COMBOKEY"],
        "TOT_ENR_M": (enr // 2).astype(int).astype(str),
        "TOT_ENR_F": (enr - enr // 2).astype(int).astype(str),
    })


# ---------------------------------------------------------------- parity


@pytest.fixture
def parity_rows():
    """A pool exercising every branch the two scorers share: a reporter, a
    big silent school in a reporting district (the 'F' path), a small school
    (shrinkage flag), a partial reporter, and a single-school district."""
    return [
        # id,                enr,   serious,       moderate,       minor
        {"COMBOKEY": "010000100001", "enrollment": 1000.0, "ARREST": 8.0, "ATTACK_NOWEAPON": 20.0, "BULLYING": 5.0},
        {"COMBOKEY": "010000100002", "enrollment": 1200.0, "ARREST": 0.0, "ATTACK_NOWEAPON": 0.0, "BULLYING": 0.0},
        {"COMBOKEY": "010000100003", "enrollment": 900.0, "ARREST": 12.0, "ATTACK_NOWEAPON": 30.0, "BULLYING": 9.0},
        {"COMBOKEY": "010000100004", "enrollment": 150.0, "ARREST": 1.0, "ATTACK_NOWEAPON": 2.0, "BULLYING": 1.0},
        # partial reporter: minor module entirely missing
        {"COMBOKEY": "010000100005", "enrollment": 600.0, "ARREST": 3.0, "ATTACK_NOWEAPON": 4.0},
        # sole school in its own district (the charter shape)
        {"COMBOKEY": "020000200001", "enrollment": 863.0, "ARREST": 0.0, "ATTACK_NOWEAPON": 0.0, "BULLYING": 0.0},
        # below MIN_ENROLLMENT
        {"COMBOKEY": "020000200002", "enrollment": 10.0, "ARREST": 0.0, "ATTACK_NOWEAPON": 0.0, "BULLYING": 0.0},
    ]


def test_db_scorer_matches_legacy_scorer_field_for_field(parity_rows):
    """The Phase-0 invariant: moving scoring to the database changed nothing.

    Same pool in, identical output — including safety_score, which only drifts
    when the *ranked pool* differs (see scoring.py's module docstring), not
    from the move itself.
    """
    wide = make_wide(parity_rows)
    legacy = crdc_process.compute_scores(wide.copy(), legacy_df_for(wide), YEAR)
    fresh = scoring.compute_scores(wide.copy(), YEAR)

    legacy = legacy.set_index("nces_school_id").sort_index()
    fresh = fresh.set_index("nces_school_id").sort_index()

    assert list(fresh.index) == list(legacy.index)

    for field in ("serious_per_1k", "moderate_per_1k", "serious_share",
                  "safety_score", "n_serious", "n_moderate", "n_minor"):
        np.testing.assert_allclose(
            fresh[field].astype(float), legacy[field].astype(float),
            rtol=0, atol=1e-9, equal_nan=True, err_msg=f"{field} diverged",
        )

    for field in ("transparency_grade", "flags", "method_version", "school_year"):
        pd.testing.assert_series_equal(
            fresh[field], legacy[field], check_names=False, obj=field,
        )

    pd.testing.assert_series_equal(
        fresh["scoreable"].astype(bool), legacy["scoreable"].astype(bool),
        check_names=False, obj="scoreable",
    )


def test_parity_fixture_actually_exercises_every_branch(parity_rows):
    """Guards the test above from silently going vacuous — if a future edit
    makes every fixture school scoreable-grade-A, the parity assertion would
    still pass while proving much less."""
    fresh = scoring.compute_scores(make_wide(parity_rows), YEAR)

    assert set(fresh["transparency_grade"]) >= {"A", "B"}
    assert not fresh["scoreable"].all(), "no unscoreable school in the fixture"
    assert fresh["scoreable"].any(), "no scoreable school in the fixture"
    assert fresh["flags"].str.contains("low_enrollment_shrunk").any()
    assert fresh["safety_score"].isna().any() and fresh["safety_score"].notna().any()


# ---------------------------------------------------------------- frame loading


def test_load_scoring_frame_reproduces_normalize_wide(seeded_schools):
    """The DB pivot must rebuild `wide` exactly as normalize() emits it —
    including NaN (not 0) for a category the school never reported."""
    conn = seeded_schools
    conn.executemany(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES (?, ?, 'CRDC', ?, ?, ?)",
        [
            ("010000100001", YEAR, "ARREST", 8, "reported"),
            ("010000100001", YEAR, "ATTACK_NOWEAPON", 20, "reported"),
            ("010000100001", YEAR, "BULLYING", None, "missing"),
            ("010000100002", YEAR, "ARREST", 0, "reported"),
            ("010000100002", YEAR, "ATTACK_NOWEAPON", 0, "reported"),
            ("010000100002", YEAR, "BULLYING", 0, "reported"),
        ],
    )
    conn.commit()

    wide = scoring.load_scoring_frame(conn, YEAR).set_index("COMBOKEY")

    assert wide.loc["010000100001", "ARREST"] == 8
    # the crux: missing must survive as NaN, never as a real zero
    assert pd.isna(wide.loc["010000100001", "BULLYING"])
    assert wide.loc["010000100002", "BULLYING"] == 0
    assert wide.loc["010000100001", "enrollment"] == 1000


def test_load_scoring_frame_adds_columns_for_never_loaded_categories(seeded_schools):
    """DRUGS_ALCOHOL et al. are seeded in the taxonomy but CRDC doesn't
    collect them. They must still appear as all-NaN columns or the tier sums
    would drop them silently."""
    conn = seeded_schools
    conn.execute(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES ('010000100001', ?, 'CRDC', 'ARREST', 3, 'reported')", (YEAR,),
    )
    conn.commit()

    wide = scoring.load_scoring_frame(conn, YEAR)

    for cat in crdc_process.SEVERITY:
        assert cat in wide.columns, f"{cat} missing from the scoring frame"
    assert wide["HOMICIDE"].isna().all()


def test_load_scoring_frame_empty_for_unknown_year(seeded_schools):
    assert scoring.load_scoring_frame(seeded_schools, "1999-00").empty


# ---------------------------------------------------------------- round trip


def test_compute_and_store_round_trips_through_the_scores_table(seeded_schools):
    conn = seeded_schools
    conn.executemany(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES (?, ?, 'CRDC', ?, ?, 'reported')",
        [
            ("010000100001", YEAR, "ARREST", 8),
            ("010000100001", YEAR, "ATTACK_NOWEAPON", 20),
            ("010000100001", YEAR, "BULLYING", 5),
            ("010000100002", YEAR, "ARREST", 0),
            ("010000100002", YEAR, "ATTACK_NOWEAPON", 1),
            ("010000100002", YEAR, "BULLYING", 0),
        ],
    )
    conn.commit()

    result = scoring.compute_and_store(conn, YEAR)
    assert result["schools"] == 2
    assert result["written"] == 2

    stored = pd.read_sql_query("SELECT * FROM scores", conn).set_index("nces_school_id")
    assert len(stored) == 2
    assert stored.loc["010000100001", "method_version"] == crdc_process.METHOD_VERSION
    assert stored.loc["010000100001", "total_incidents"] == 33


def test_dry_run_writes_nothing(seeded_schools):
    conn = seeded_schools
    conn.execute(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES ('010000100001', ?, 'CRDC', 'ARREST', 3, 'reported')", (YEAR,),
    )
    conn.commit()

    scoring.compute_and_store(conn, YEAR, dry_run=True)

    assert conn.execute("SELECT count(*) FROM scores").fetchone()[0] == 0


def test_verify_against_stored_reports_clean_when_nothing_changed(seeded_schools):
    conn = seeded_schools
    conn.executemany(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES (?, ?, 'CRDC', ?, ?, 'reported')",
        [
            ("010000100001", YEAR, "ARREST", 8),
            ("010000100001", YEAR, "ATTACK_NOWEAPON", 20),
            ("010000100001", YEAR, "BULLYING", 5),
            ("010000100002", YEAR, "ARREST", 1),
            ("010000100002", YEAR, "ATTACK_NOWEAPON", 2),
            ("010000100002", YEAR, "BULLYING", 3),
        ],
    )
    conn.commit()
    scoring.compute_and_store(conn, YEAR)

    result = scoring.compute_and_store(conn, YEAR, dry_run=True, verify=True)["verification"]

    assert result["exact_fields_match"]
    assert result["safety_score_drift"]["max"] == 0.0
    assert result["only_in_stored"] == 0 and result["only_in_fresh"] == 0


def test_verify_against_stored_catches_a_real_change(seeded_schools):
    """Insurance that the verifier isn't trivially passing."""
    conn = seeded_schools
    conn.executemany(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES (?, ?, 'CRDC', ?, ?, 'reported')",
        [
            ("010000100001", YEAR, "ARREST", 8),
            ("010000100001", YEAR, "ATTACK_NOWEAPON", 20),
            ("010000100001", YEAR, "BULLYING", 5),
            ("010000100002", YEAR, "ARREST", 1),
            ("010000100002", YEAR, "ATTACK_NOWEAPON", 2),
            ("010000100002", YEAR, "BULLYING", 3),
        ],
    )
    conn.commit()
    scoring.compute_and_store(conn, YEAR)

    conn.execute("UPDATE scores SET serious_per_1k = 999 WHERE nces_school_id = '010000100001'")
    conn.commit()

    result = scoring.compute_and_store(conn, YEAR, dry_run=True, verify=True)["verification"]

    assert not result["exact_fields_match"]
    assert result["mismatches"]["serious_per_1k"] == 1


# ---------------------------------------------------------------- known v0.2.0 defects
# Documented, not fixed here. METHOD_VERSION 1.0.0 replaces the district-peer
# machinery these lock in; each has a matching failing-by-design counterpart
# planned in the v2 test suite.


def test_v0_2_0_scores_a_silent_single_school_district_as_safest():
    """Regression-locks the Chicago charter bug so the v2 fix is provably a fix.

    Horizon Science Acad-McKinley Park: 863 students, zero incidents, sole
    school in LEAID 1701410. Because it IS its own district, the shrinkage
    target is its own zero and `big_and_silent` compares it to itself — so
    v0.2.0 hands it grade A and the top score. When v1.0.0 lands, this test
    should be inverted, not deleted.
    """
    wide = make_wide([
        {"COMBOKEY": "170141000001", "enrollment": 863.0,
         "ARREST": 0.0, "ATTACK_NOWEAPON": 0.0, "BULLYING": 0.0},
        {"COMBOKEY": "170993000001", "enrollment": 4384.0,
         "ARREST": 16.0, "ATTACK_NOWEAPON": 40.0, "BULLYING": 12.0},
        {"COMBOKEY": "170993000002", "enrollment": 1200.0,
         "ARREST": 9.0, "ATTACK_NOWEAPON": 25.0, "BULLYING": 7.0},
    ])
    out = scoring.compute_scores(wide, YEAR).set_index("nces_school_id")

    charter = out.loc["170141000001"]
    assert charter["transparency_grade"] == "A"
    assert bool(charter["scoreable"]) is True
    assert charter["serious_per_1k"] == 0.0
    assert charter["safety_score"] == out["safety_score"].max()


def test_v0_2_0_treats_a_missing_module_as_zero_in_the_score():
    """The `.fillna(0)` defect: a school that reported nothing for a whole
    tier is scored as if it reported zero for it, i.e. missing data *improves*
    the score. Two schools identical except one is missing its moderate
    module must NOT tie — but under v0.2.0 they do."""
    wide = make_wide([
        {"COMBOKEY": "010000100001", "enrollment": 1000.0,
         "ARREST": 2.0, "ATTACK_NOWEAPON": 0.0, "BULLYING": 1.0},
        # same, but the moderate module is missing rather than a reported zero
        {"COMBOKEY": "010000100002", "enrollment": 1000.0,
         "ARREST": 2.0, "BULLYING": 1.0},
    ])
    out = scoring.compute_scores(wide, YEAR).set_index("nces_school_id")

    assert out.loc["010000100001", "safety_score"] == out.loc["010000100002", "safety_score"]
