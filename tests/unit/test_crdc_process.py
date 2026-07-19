import pandas as pd

from school_safety_db.pipeline.crdc_process import (
    clean_count,
    compute_scores,
    find_columns,
    normalize,
)

# Column names match the REAL 2021-22 CRDC school-level module CSVs
# (verified against the actual downloaded files, not guessed) — see the
# COLUMN_MAP docstring in crdc_process.py for how each ambiguity was
# resolved (disability-status buckets summed for ARR/REF, aggregate-only
# for tier-0 OSS/EXP/CORP, HOMICIDE as a Yes/No indicator, enrollment split
# by sex).
CRDC_COLUMNS = {
    "COMBOKEY": ["010000100001", "010000100002"],
    "TOT_ENR_M": [500, 500],
    "TOT_ENR_F": [500, 500],
    "SCH_HOMICIDE_IND": ["No", "No"],
    "SCH_OFFENSE_RAPE": [0, 0],
    "SCH_OFFENSE_BATT": [0, 0],
    "SCH_OFFENSE_ROBWW": [0, 0],
    "SCH_OFFENSE_ATTWW": [1, 0],
    "SCH_OFFENSE_THRWW": [0, 0],
    "SCH_OFFENSE_POSSWX": [0, 0],
    "TOT_DISCWODIS_ARR_M": [0, 0],
    "TOT_DISCWODIS_ARR_F": [0, 0],
    "TOT_DISCWDIS_ARR_IDEA_M": [0, 0],
    "TOT_DISCWDIS_ARR_IDEA_F": [0, 0],
    "TOT_DISCWODIS_REF_M": [1, 0],
    "TOT_DISCWODIS_REF_F": [1, 0],
    "TOT_DISCWDIS_REF_IDEA_M": [0, 0],
    "TOT_DISCWDIS_REF_IDEA_F": [0, 0],
    "SCH_OFFENSE_ATTWOW": [10, 0],
    "SCH_OFFENSE_THRWOW": [0, 0],
    "SCH_OFFENSE_ROBWOW": [0, 0],
    "SCH_HBALLEGATIONS_SEX": [0, 0],
    "SCH_HBALLEGATIONS_RAC": [0, 0],
    "SCH_HBALLEGATIONS_DIS": [0, 0],
    "TOT_HBREPORTED_SEX_M": [8, 0],
    "TOT_HBREPORTED_SEX_F": [7, 0],
    "TOT_HBREPORTED_RAC_M": [0, 0],
    "TOT_HBREPORTED_RAC_F": [0, 0],
    "TOT_HBREPORTED_DIS_M": [0, 0],
    "TOT_HBREPORTED_DIS_F": [0, 0],
    "SCH_PSOOSINSTANCES_ALL": [5, 0],
    "TOT_PSDISC_EXP_M": [0, 0],
    "TOT_PSDISC_EXP_F": [0, 0],
    "TOT_PSDISC_CORP_M": [0, 0],
    "TOT_PSDISC_CORP_F": [0, 0],
}


def _df():
    return pd.DataFrame(CRDC_COLUMNS)


def test_find_columns_matches_exact_offense_column():
    df = _df()
    cols = find_columns(df, [r"^SCH_OFFENSE_ATTWW$"])
    assert cols == ["SCH_OFFENSE_ATTWW"]


def test_find_columns_sums_disability_status_buckets():
    df = _df()
    cols = find_columns(df, [r"^TOT_DISCWODIS_REF_[MF]$", r"^TOT_DISCWDIS_REF_IDEA_[MF]$"])
    assert set(cols) == {
        "TOT_DISCWODIS_REF_M", "TOT_DISCWODIS_REF_F",
        "TOT_DISCWDIS_REF_IDEA_M", "TOT_DISCWDIS_REF_IDEA_F",
    }


def test_clean_count_flags_negative_reserve_codes():
    s = pd.Series([5, -1, -11, None])
    values, status = clean_count(s)
    assert list(status) == ["reported", "missing", "suppressed", "missing"]
    assert values.iloc[0] == 5
    assert pd.isna(values.iloc[1])


def test_homicide_indicator_converted_to_numeric():
    df = _df()
    df.loc[0, "SCH_HOMICIDE_IND"] = "Yes"
    incidents, wide = normalize(df, "2021-22")
    assert wide.loc[wide["COMBOKEY"] == "010000100001", "HOMICIDE"].iloc[0] == 1
    assert wide.loc[wide["COMBOKEY"] == "010000100002", "HOMICIDE"].iloc[0] == 0


def test_enrollment_sums_all_sex_columns_not_just_first():
    """Regression test: an earlier version took only the alphabetically-first
    matched enrollment column (TOT_ENR_F), silently reporting every school's
    female-only headcount as its total enrollment. Real 2021-22 data splits
    enrollment by sex across TOT_ENR_M/F/X with no single total column.
    """
    df = _df()
    incidents, wide = normalize(df, "2021-22")
    scores = compute_scores(wide, df, "2021-22")
    enrollment = scores[scores["nces_school_id"] == "010000100001"]["enrollment"].iloc[0]
    assert enrollment == 1000  # 500 (M) + 500 (F), not just 500


def test_non_reporter_flagged_as_insufficient_when_peer_reports():
    """The core trust feature: a school reporting zero everything, next to a
    peer in the same district that reports plenty, must NOT get a safety
    score — it should be flagged as a suspected non-reporter instead.
    """
    df = _df()
    incidents, wide = normalize(df, "2021-22")
    scores = compute_scores(wide, df, "2021-22")

    silent = scores[scores["nces_school_id"] == "010000100002"].iloc[0]
    reporter = scores[scores["nces_school_id"] == "010000100001"].iloc[0]

    assert reporter["scoreable"]
    assert pd.notna(reporter["safety_score"])

    # Silent school's district has only one peer (the reporter), so the
    # zero-outlier check needs enrollment > 500 and district avg > 5 —
    # this fixture's silent school is exactly the "big and silent" case.
    assert not silent["scoreable"]
    assert pd.isna(silent["safety_score"])
    assert silent["transparency_grade"] == "F"
    assert "insufficient_data" in silent["flags"]


def test_incidents_normalized_long_format_has_expected_categories():
    df = _df()
    incidents, _ = normalize(df, "2021-22")
    assert set(incidents["category_code"]) >= {"HOMICIDE", "ATTACK_WEAPON", "BULLYING"}
    assert (incidents["source_id"] == "CRDC").all()
