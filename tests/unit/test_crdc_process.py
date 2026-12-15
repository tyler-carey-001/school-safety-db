import pandas as pd

from school_safety_db.pipeline.crdc_process import (
    clean_count,
    extract_enrollment,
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
        "TOT_DISCWODIS_REF_M",
        "TOT_DISCWODIS_REF_F",
        "TOT_DISCWDIS_REF_IDEA_M",
        "TOT_DISCWDIS_REF_IDEA_F",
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
    enrollment_df = extract_enrollment(df, wide, "2021-22")
    enrollment = enrollment_df[enrollment_df["nces_school_id"] == "010000100001"]["enrollment"].iloc[0]
    assert enrollment == 1000  # 500 (M) + 500 (F), not just 500


# test_non_reporter_flagged_as_insufficient_when_peer_reports lived here. It
# asserted the v0.2.0 "big and silent" path (enrollment > 500 AND the school's
# own district averaging > 5 incidents), which METHOD_VERSION 1.0.0 deleted —
# that check compared a school to its own district and so could never flag a
# district or territory that was silent as a whole. The trust feature it
# guarded now lives in tests/unit/test_scoring.py
# (test_v1_0_0_flags_a_silent_single_school_district) and
# tests/unit/test_peers.py, against the national peer cohort that replaced it.


def test_incidents_normalized_long_format_has_expected_categories():
    df = _df()
    incidents, _ = normalize(df, "2021-22")
    assert set(incidents["category_code"]) >= {"HOMICIDE", "ATTACK_WEAPON", "BULLYING"}
    assert (incidents["source_id"] == "CRDC").all()
