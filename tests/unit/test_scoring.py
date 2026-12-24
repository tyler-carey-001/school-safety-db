"""Tests for pipeline/scoring.py — the database-driven scoring path.

These cover METHOD_VERSION 1.0.0, the peer-relative method. Two tests near the
bottom are the inverted v0.2.0 defect locks — same fixtures, flipped
assertions — kept that way so the diff is evidence the defects are fixed
rather than a claim that they are.

The legacy parity tests were removed with the legacy scorer; see the comment
where they used to be.
"""

import numpy as np
import pandas as pd
import pytest

from school_safety_db.pipeline import crdc_process, scoring

YEAR = "2021-22"


def make_wide(rows: list[dict]) -> pd.DataFrame:
    """Wide frame in the shape load_scoring_frame() emits: COMBOKEY + one col
    per category + the directory columns the peer cohort needs.

    `grade_low`/`grade_high`/`name` default here rather than being required of every test
    row — method 1.0.0 reads them from `schools`, and only the tests that care
    about the cohort need to set them.
    """
    base = {cat: np.nan for cat in crdc_process.SEVERITY}
    base["grade_low"] = "09"
    base["grade_high"] = "12"
    base["name"] = "Test School"
    return pd.DataFrame([{**base, **r} for r in rows])


def legacy_df_for(wide: pd.DataFrame) -> pd.DataFrame:
    """The raw-CRDC frame the legacy scorer reads enrollment out of.

    Real 2021-22 splits enrollment across TOT_ENR_M/F/X and the legacy code
    sums all matched columns, so the parity fixture has to split it too — a
    single TOT_ENR column would not exercise the same path.
    """
    enr = wide["enrollment"].fillna(0)
    return pd.DataFrame(
        {
            "COMBOKEY": wide["COMBOKEY"],
            "TOT_ENR_M": (enr // 2).astype(int).astype(str),
            "TOT_ENR_F": (enr - enr // 2).astype(int).astype(str),
        }
    )


# ---------------------------------------------------------------- parity


@pytest.fixture
def parity_rows():
    """A pool exercising every branch the two scorers share: a reporter, a
    big silent school in a reporting district (the 'F' path), a small school
    (shrinkage flag), a partial reporter, and a single-school district."""
    return [
        # id,                enr,   serious,       moderate,       minor
        {
            "COMBOKEY": "010000100001",
            "enrollment": 1000.0,
            "ARREST": 8.0,
            "ATTACK_NOWEAPON": 20.0,
            "BULLYING": 5.0,
        },
        {
            "COMBOKEY": "010000100002",
            "enrollment": 1200.0,
            "ARREST": 0.0,
            "ATTACK_NOWEAPON": 0.0,
            "BULLYING": 0.0,
        },
        {
            "COMBOKEY": "010000100003",
            "enrollment": 900.0,
            "ARREST": 12.0,
            "ATTACK_NOWEAPON": 30.0,
            "BULLYING": 9.0,
        },
        {
            "COMBOKEY": "010000100004",
            "enrollment": 150.0,
            "ARREST": 1.0,
            "ATTACK_NOWEAPON": 2.0,
            "BULLYING": 1.0,
        },
        # partial reporter: minor module entirely missing
        {"COMBOKEY": "010000100005", "enrollment": 600.0, "ARREST": 3.0, "ATTACK_NOWEAPON": 4.0},
        # sole school in its own district (the charter shape)
        {
            "COMBOKEY": "020000200001",
            "enrollment": 863.0,
            "ARREST": 0.0,
            "ATTACK_NOWEAPON": 0.0,
            "BULLYING": 0.0,
        },
        # below MIN_ENROLLMENT
        {
            "COMBOKEY": "020000200002",
            "enrollment": 10.0,
            "ARREST": 0.0,
            "ATTACK_NOWEAPON": 0.0,
            "BULLYING": 0.0,
        },
    ]


# test_db_scorer_matches_legacy_scorer_field_for_field lived here. It held the
# Phase-0 invariant — that moving scoring out of the CRDC parser changed
# nothing — and it passed. It was removed with `crdc_process.compute_scores` in
# the METHOD_VERSION 1.0.0 commit: the new method reads grade_high, name and
# incident_categories.severity_tier, none of which exist in the CRDC frame, so
# there is no longer a second implementation to be at parity with. v0.2.0 last
# existed at commit b70feb2. Deliberately not kept alive as a frozen fixture —
# that would reintroduce the duplicate under a different name.


def test_fixture_actually_exercises_every_branch(parity_rows):
    """Guards the suite from silently going vacuous — if a future threshold
    edit made every fixture school scoreable-grade-A, the assertions elsewhere
    would still pass while proving much less."""
    rates = pd.Series(10.0, index=[r["COMBOKEY"] for r in parity_rows])
    fresh = scoring.compute_scores(make_wide(parity_rows), YEAR, peer_rates=rates)

    assert set(fresh["transparency_grade"]) >= {"A", "C"}
    assert not fresh["scoreable"].all(), "no unscoreable school in the fixture"
    assert fresh["scoreable"].any(), "no scoreable school in the fixture"
    assert fresh["flags"].str.contains("low_enrollment_shrunk").any()
    assert fresh["safety_score"].isna().any() and fresh["safety_score"].notna().any()


def test_the_whole_grade_scale_is_reachable(parity_rows):
    """v0.2.0's real failure was structural: D and E were assigned by no code
    path at all, so 94.4% of the database was an A. A threshold edit that made
    any letter unreachable again would be the same bug wearing new numbers."""
    rows = list(parity_rows) + [
        # big and silent against a real peer bar -> E
        {
            "COMBOKEY": "030000300001",
            "enrollment": 3000.0,
            "ARREST": 0.0,
            "ATTACK_NOWEAPON": 0.0,
            "BULLYING": 0.0,
        },
        # mid-size and silent -> D
        {
            "COMBOKEY": "030000300002",
            "enrollment": 500.0,
            "ARREST": 0.0,
            "ATTACK_NOWEAPON": 0.0,
            "BULLYING": 0.0,
        },
    ]
    rates = pd.Series(10.0, index=[r["COMBOKEY"] for r in rows])
    out = scoring.compute_scores(make_wide(rows), YEAR, peer_rates=rates)
    assert {"A", "C", "D", "E"} <= set(out["transparency_grade"])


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
        "VALUES ('010000100001', ?, 'CRDC', 'ARREST', 3, 'reported')",
        (YEAR,),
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
    assert stored.loc["010000100001", "method_version"] == scoring.METHOD_VERSION
    assert stored.loc["010000100001", "total_incidents"] == 33


def test_dry_run_writes_nothing(seeded_schools):
    conn = seeded_schools
    conn.execute(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES ('010000100001', ?, 'CRDC', 'ARREST', 3, 'reported')",
        (YEAR,),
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


# ---------------------------------------------------------------- v0.2.0 defects, now fixed
# These two locked in known v0.2.0 defects so the v1.0.0 fix would be provably
# a fix. CLAUDE.md: "when METHOD_VERSION 1.0.0 lands, invert those two rather
# than deleting them." Both fixtures below are UNCHANGED from the versions that
# asserted the broken behavior — only the assertions flipped, which is what
# makes the diff evidence rather than a claim.
#
# A 3-school fixture cannot fill a 1,500-school rolling window, so the peer
# reference rate is injected via `peer_rates`. That is the only accommodation;
# the grade logic under test is production's.


def test_v1_0_0_flags_a_silent_single_school_district():
    """Was: test_v0_2_0_scores_a_silent_single_school_district_as_safest.

    Horizon Science Acad-McKinley Park: 863 students, zero incidents, sole
    school in LEAID 1701410. Under v0.2.0 it WAS its own district, so the
    shrinkage target was its own zero and `big_and_silent` compared it to
    itself — grade A and the top safety score in the pool. v1.0.0 never
    references the district, so being alone in one buys nothing.
    """
    wide = make_wide(
        [
            {
                "COMBOKEY": "170141000001",
                "enrollment": 863.0,
                "ARREST": 0.0,
                "ATTACK_NOWEAPON": 0.0,
                "BULLYING": 0.0,
            },
            {
                "COMBOKEY": "170993000001",
                "enrollment": 4384.0,
                "ARREST": 16.0,
                "ATTACK_NOWEAPON": 40.0,
                "BULLYING": 12.0,
            },
            {
                "COMBOKEY": "170993000002",
                "enrollment": 1200.0,
                "ARREST": 9.0,
                "ATTACK_NOWEAPON": 25.0,
                "BULLYING": 7.0,
            },
        ]
    )
    # A modest peer bar: 10 incidents per 1,000 students.
    rates = pd.Series(10.0, index=wide["COMBOKEY"])
    out = scoring.compute_scores(wide, YEAR, peer_rates=rates).set_index("nces_school_id")

    charter = out.loc["170141000001"]
    assert charter["transparency_grade"] in ("D", "E")
    assert bool(charter["scoreable"]) is False
    assert pd.isna(charter["safety_score"])
    assert charter["expected_incidents"] > 0
    assert "silent_record" in charter["flags"]
    # The load-bearing negative: it is no longer the safest school in the pool.
    assert out["safety_score"].idxmax() != "170141000001"


def test_v1_0_0_does_not_reward_a_missing_module():
    """Was: test_v0_2_0_treats_a_missing_module_as_zero_in_the_score.

    The `.fillna(0)` defect: a school missing a whole tier was scored as if it
    had reported zero for it, so missing data *improved* the score and the two
    schools below tied. They must not tie now — the incomplete one reports
    fewer categories and cannot outrank the complete one.
    """
    wide = make_wide(
        [
            {
                "COMBOKEY": "010000100001",
                "enrollment": 1000.0,
                "ARREST": 2.0,
                "ATTACK_NOWEAPON": 0.0,
                "BULLYING": 1.0,
            },
            # same, but the moderate module is missing rather than a reported zero
            {"COMBOKEY": "010000100002", "enrollment": 1000.0, "ARREST": 2.0, "BULLYING": 1.0},
        ]
    )
    rates = pd.Series(2.0, index=wide["COMBOKEY"])
    out = scoring.compute_scores(wide, YEAR, peer_rates=rates).set_index("nces_school_id")

    complete, partial = out.loc["010000100001"], out.loc["010000100002"]
    assert partial["categories_reported"] < complete["categories_reported"]
    # Letters sort correctly: A < B < C, so "not better than" is <= on the string.
    assert complete["transparency_grade"] <= partial["transparency_grade"]
    # Missing data must never buy a better score than reporting a zero.
    if pd.notna(partial["safety_score"]) and pd.notna(complete["safety_score"]):
        assert partial["safety_score"] <= complete["safety_score"]
