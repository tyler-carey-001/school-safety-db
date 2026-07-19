"""crdc_process.py — CRDC public-use file -> normalized incidents + scores.

Vendored from <prototype-files>/process_crdc.py, made
importable (the CLI wrapper now lives in cli.py's `process-crdc` command).
Logic is unchanged from the original prototype script.

Pipeline:
  1. Load CRDC school-level module CSVs (offenses, arrests/referrals,
     harassment, suspensions) + enrollment.
  2. Clean CRDC reserve codes (negative values = suppressed/missing).
  3. Map source columns -> canonical incident categories (schema.sqlite.sql).
  4. Compute per-school metrics:
       - serious_per_1k (Bayesian shrinkage toward district rate)
       - serious_share  (severity mix: tier-3 / all tier>=1)
       - transparency grade (zero-outlier detection vs district peers)
       - safety_score 0-100
  5. Return incidents (long) and scores (wide) DataFrames for the loader to
     upsert into SQLite.

IMPORTANT — verify column names against the codebook for your CRDC year.
Variable names shift between collections. Run with --list-columns first
(`school-safety-db process-crdc --data-dir ... --list-columns`) and adjust
COLUMN_MAP below. The patterns given match recent collections but are a
starting point, not gospel.
"""

import glob
import os
import re
import sys

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------

# CRDC reserve codes (all negative). Anything < 0 is not a real count.
# -9 ~ not applicable/skip logic, -5 ~ data not usable/missing collection
# question, -11 ~ suppressed elsewhere. Verified against real 2021-22 school
# module CSVs: -9 and -5 both show up as reserve codes across offense/HB
# columns; neither is a legitimate count.
SUPPRESSED_CODES = {-11}          # privacy-masked: school DID report
MISSING_IF_NEGATIVE = True        # every other negative -> 'missing'

# Indicator (Yes/No) columns that get converted to 1/0 before COLUMN_MAP
# matching runs — CRDC reports homicide as a Yes/No flag per school rather
# than a count (rare enough that a flag is what's collected).
INDICATOR_COLUMNS = {"SCH_HOMICIDE_IND"}

# Map canonical category -> list of regexes matched against CRDC column
# names (case-insensitive). Multiple matches are summed. Reconciled against
# the REAL 2021-22 school-level module CSVs (Offenses, Harassment and
# Bullying, Referrals and Arrests, Corporal Punishment, Suspensions,
# Expulsions, Enrollment) — this is NOT the same naming scheme as older CRDC
# collections, and required real reconciliation, not just --list-columns
# rubber-stamping:
#   - SEX_ASSAULT is split into SCH_OFFENSE_RAPE + SCH_OFFENSE_BATT (rape and
#     sexual battery are reported as two separate offense counts).
#   - ARREST/LE_REFERRAL have no single total column; CRDC reports them
#     disaggregated by disability status only (TOT_DISCWODIS_* = without
#     disabilities, TOT_DISCWDIS_*_IDEA = with disabilities under IDEA) —
#     these two buckets are mutually exclusive, so summing both IS the
#     correct total (not double-counting).
#   - OSS/EXPULSION/CORPORAL (tier 0) have BOTH a plain aggregate
#     (TOT_PSDISC_* / SCH_PSOOSINSTANCES_ALL) AND a redundant
#     disability-status breakdown of the SAME total (WODIS/WDIS_IDEA, or
#     _ALL/_IDEA) — using both would double-count, so these patterns
#     deliberately match ONLY the aggregate. Tier 0 doesn't feed the score
#     (see compute_scores' tiers dict, which only sums tiers 1-3), so this
#     only affects the displayed discipline-action counts, not safety_score.
#   - BULLYING sums TOT_HBREPORTED_{SEX,RAC,DIS}_M/F — these are three
#     different protected-basis breakdowns of "students reported for
#     bullying," which DO overlap (a student harassed on multiple bases is
#     counted in each). Acceptable for a tier-1/denominator-only category
#     (weight 0.5, capped) but documented here as a known overcount, not a
#     precise unique-student count.
COLUMN_MAP = {
    # tier 3 — serious / hard to hide
    "HOMICIDE":         [r"^SCH_HOMICIDE_IND$"],
    "SEX_ASSAULT":      [r"^SCH_OFFENSE_RAPE$", r"^SCH_OFFENSE_BATT$"],
    "ROBBERY_WEAPON":   [r"^SCH_OFFENSE_ROBWW$"],
    "ATTACK_WEAPON":    [r"^SCH_OFFENSE_ATTWW$"],
    "THREAT_WEAPON":    [r"^SCH_OFFENSE_THRWW$"],
    "FIREARM_POSSESS":  [r"^SCH_OFFENSE_POSSWX$"],
    "ARREST":           [r"^TOT_DISCWODIS_ARR_[MF]$", r"^TOT_DISCWDIS_ARR_IDEA_[MF]$"],
    "LE_REFERRAL":      [r"^TOT_DISCWODIS_REF_[MF]$", r"^TOT_DISCWDIS_REF_IDEA_[MF]$"],
    # tier 2 — moderate
    "ATTACK_NOWEAPON":  [r"^SCH_OFFENSE_ATTWOW$"],
    "THREAT_NOWEAPON":  [r"^SCH_OFFENSE_THRWOW$"],
    "ROBBERY_NOWEAPON": [r"^SCH_OFFENSE_ROBWOW$"],
    "SEX_HARASSMENT":   [r"^SCH_HBALLEGATIONS_SEX$"],
    "HATE_BIAS":        [r"^SCH_HBALLEGATIONS_RAC$", r"^SCH_HBALLEGATIONS_DIS$"],
    # tier 1 — minor / context (denominator) — see overcount caveat above
    "BULLYING":         [r"^TOT_HBREPORTED_(SEX|RAC|DIS)_[MF]$"],
    # tier 0 — discipline actions (context only, not incidents, don't feed the score)
    "OSS":              [r"^SCH_PSOOSINSTANCES_ALL$"],
    "EXPULSION":        [r"^TOT_PSDISC_EXP_[MF]$"],
    "CORPORAL":         [r"^TOT_PSDISC_CORP_[MF]$"],
}

SEVERITY = {  # mirror of incident_categories in sql/schema.sqlite.sql
    "HOMICIDE": 3, "SEX_ASSAULT": 3, "ROBBERY_WEAPON": 3, "ATTACK_WEAPON": 3,
    "THREAT_WEAPON": 3, "FIREARM_POSSESS": 3, "ARREST": 3, "LE_REFERRAL": 3,
    "ATTACK_NOWEAPON": 2, "THREAT_NOWEAPON": 2, "ROBBERY_NOWEAPON": 2,
    "SEX_HARASSMENT": 2, "HATE_BIAS": 2,
    "BULLYING": 1,
    "OSS": 0, "EXPULSION": 0, "CORPORAL": 0,
}

SEVERITY_WEIGHT = {3: 6.0, 2: 2.0, 1: 0.5}   # weighting for the score
SHRINKAGE_K = 400        # pseudo-enrollment pulled toward district rate
MIN_ENROLLMENT = 25      # below this: never scoreable
METHOD_VERSION = "0.2.0"  # bumped: COLUMN_MAP + enrollment-sum fix, reconciled vs real 2021-22 data


# ----------------------------------------------------------------------
# Loading
# ----------------------------------------------------------------------

def load_crdc_dir(data_dir: str) -> pd.DataFrame:
    """Load and merge all CRDC school-level CSVs in a directory on COMBOKEY.

    The public-use release ships as one wide file or as per-module files
    (Offenses.csv, Harassment and Bullying.csv, Suspensions.csv, ...).
    We outer-merge every CSV found on the school key.
    """
    paths = sorted(glob.glob(os.path.join(data_dir, "*.csv")))
    if not paths:
        sys.exit(f"No CSVs found in {data_dir}")

    merged = None
    for p in paths:
        df = pd.read_csv(p, dtype=str, low_memory=False, encoding_errors="replace")
        df.columns = [c.strip().upper() for c in df.columns]
        key = detect_key(df)
        if key is None:
            print(f"  skip (no school key): {os.path.basename(p)}")
            continue
        df = df.rename(columns={key: "COMBOKEY"})
        df["COMBOKEY"] = df["COMBOKEY"].str.zfill(12)
        df = df.drop_duplicates("COMBOKEY")
        print(f"  loaded {os.path.basename(p)}: {len(df):,} schools, {df.shape[1]} cols")
        if merged is None:
            merged = df
        else:
            # keep identity cols from first file only
            dupes = [c for c in df.columns if c in merged.columns and c != "COMBOKEY"]
            merged = merged.merge(df.drop(columns=dupes), on="COMBOKEY", how="outer")
    return merged


def detect_key(df: pd.DataFrame):
    for cand in ("COMBOKEY", "NCESSCH", "SCHID_NCES"):
        if cand in df.columns:
            return cand
    if {"LEAID", "SCHID"} <= set(df.columns):
        df["COMBOKEY"] = df["LEAID"].str.zfill(7) + df["SCHID"].str.zfill(5)
        return "COMBOKEY"
    return None


def find_columns(df: pd.DataFrame, patterns) -> list:
    cols = []
    for pat in patterns:
        rx = re.compile(pat, re.IGNORECASE)
        cols += [c for c in df.columns if rx.search(c)]
    # Prefer TOT_* aggregate columns when demographic breakouts exist;
    # otherwise we'd double count (CRDC often has per-race/sex columns
    # plus a total).
    tot = [c for c in cols if c.startswith("TOT_") or "_TOT" in c]
    return sorted(set(tot if tot else cols))


def clean_count(series: pd.Series):
    """Return (values, status) where status ∈ reported/suppressed/missing."""
    v = pd.to_numeric(series, errors="coerce")
    status = pd.Series("reported", index=v.index)
    status[v.isna()] = "missing"
    for code in SUPPRESSED_CODES:
        status[v == code] = "suppressed"
    if MISSING_IF_NEGATIVE:
        status[(v < 0) & (status == "reported")] = "missing"
    v = v.where(status == "reported")
    return v, status


# ----------------------------------------------------------------------
# Normalization
# ----------------------------------------------------------------------

def _convert_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Convert Yes/No indicator columns (e.g. SCH_HOMICIDE_IND) to 1/0 so
    clean_count()'s numeric parsing treats them like any other count column.
    Reserve codes (-9, -5, ...) pass through untouched — clean_count() still
    catches those via MISSING_IF_NEGATIVE.
    """
    df = df.copy()
    for col in INDICATOR_COLUMNS:
        if col in df.columns:
            df[col] = df[col].replace({"Yes": "1", "No": "0"})
    return df


def normalize(df: pd.DataFrame, school_year: str):
    """Wide CRDC -> long normalized incidents; returns (incidents, wide_counts)."""
    df = _convert_indicators(df)
    records = []
    wide = pd.DataFrame({"COMBOKEY": df["COMBOKEY"]})

    for cat, patterns in COLUMN_MAP.items():
        cols = find_columns(df, patterns)
        if not cols:
            print(f"  ! no columns matched {cat} — check COLUMN_MAP vs codebook")
            wide[cat] = np.nan
            continue
        vals = pd.DataFrame(index=df.index)
        statuses = pd.DataFrame(index=df.index)
        for c in cols:
            vals[c], statuses[c] = clean_count(df[c])
        summed = vals.sum(axis=1, min_count=1)  # NaN only if ALL parts missing
        wide[cat] = summed.values

        any_suppressed = (statuses == "suppressed").any(axis=1)
        all_missing = (statuses == "missing").all(axis=1)
        status = np.where(all_missing, "missing",
                 np.where(any_suppressed & summed.isna(), "suppressed", "reported"))

        records.append(pd.DataFrame({
            "nces_school_id": df["COMBOKEY"],
            "school_year": school_year,
            "source_id": "CRDC",
            "category_code": cat,
            "count": summed,
            "count_status": status,
            "source_field": "+".join(cols)[:250],
        }))
        print(f"  {cat:<17} <- {len(cols)} col(s), e.g. {cols[0]}")

    incidents = pd.concat(records, ignore_index=True)
    return incidents, wide


# ----------------------------------------------------------------------
# Scoring
# ----------------------------------------------------------------------

def compute_scores(wide: pd.DataFrame, df: pd.DataFrame, school_year: str) -> pd.DataFrame:
    s = wide.copy()
    s["LEAID"] = s["COMBOKEY"].str[:7]

    # enrollment — real 2021-22 data reports this split by sex (TOT_ENR_M,
    # TOT_ENR_F, TOT_ENR_X), never as one column. Summing all matched
    # columns is required here, not just the first one (an earlier version
    # of this code took enr_cols[0] alone, which silently undercounted every
    # school to its female-only enrollment — caught by testing against the
    # real file, not by inspection).
    enr_cols = find_columns(df, [r"^TOT_ENR", r"^SCH_ENR", r"TOTAL.*ENROLL"])
    if enr_cols:
        enr_vals = pd.DataFrame({c: clean_count(df[c])[0] for c in enr_cols})
        s["enrollment"] = enr_vals.sum(axis=1, min_count=1).values
    else:
        print("  ! no enrollment column found — join CCD enrollment instead")
        s["enrollment"] = np.nan

    tiers = {t: [c for c, tv in SEVERITY.items() if tv == t and c in s] for t in (1, 2, 3)}
    s["n_serious"] = s[tiers[3]].sum(axis=1, min_count=1)
    s["n_moderate"] = s[tiers[2]].sum(axis=1, min_count=1)
    s["n_minor"] = s[tiers[1]].sum(axis=1, min_count=1)
    s["n_all"] = s[["n_serious", "n_moderate", "n_minor"]].sum(axis=1, min_count=1)

    # severity mix: share of reported incidents that are serious
    s["serious_share"] = np.where(s["n_all"] > 0, s["n_serious"] / s["n_all"], np.nan)

    # ---- Bayesian shrinkage of serious rate toward district rate ----
    dist = s.groupby("LEAID").agg(d_serious=("n_serious", "sum"),
                                  d_enr=("enrollment", "sum"))
    s = s.merge(dist, on="LEAID", how="left")
    d_rate = (s["d_serious"] / s["d_enr"]).fillna(0)
    s["serious_per_1k"] = 1000 * (
        (s["n_serious"].fillna(0) + SHRINKAGE_K * d_rate)
        / (s["enrollment"] + SHRINKAGE_K)
    )
    s["moderate_per_1k"] = 1000 * s["n_moderate"].fillna(0) / s["enrollment"]

    # ---- Transparency: zero-outlier detection ----
    # A school reporting zero across the board while district peers of its
    # size report plenty is a suspected non-reporter, not a safe school.
    modules = ["n_serious", "n_moderate", "n_minor"]
    s["modules_reported"] = s[modules].notna().sum(axis=1)
    s["reported_anything"] = s["n_all"].fillna(0) > 0
    exp_all = s.groupby("LEAID")["n_all"].transform(
        lambda x: x.sum() / max(x.notna().sum(), 1))
    big_and_silent = (s["enrollment"] > 500) & (~s["reported_anything"]) & (exp_all > 5)

    grade = np.select(
        [
            (s["modules_reported"] == 3) & ~big_and_silent,
            (s["modules_reported"] == 2) & ~big_and_silent,
            (s["modules_reported"] >= 1) & ~big_and_silent,
            big_and_silent,
        ],
        ["A", "B", "C", "F"],
        default="F",
    )
    s["transparency_grade"] = grade

    # ---- Safety score 0-100 ----
    w = (SEVERITY_WEIGHT[3] * s["serious_per_1k"].fillna(0)
         + SEVERITY_WEIGHT[2] * s["moderate_per_1k"].fillna(0).clip(upper=200)
         + SEVERITY_WEIGHT[1] * (1000 * s["n_minor"].fillna(0)
                                 / s["enrollment"]).clip(upper=200))
    # percentile within state-free national pool -> 0..100 (higher = safer)
    s["safety_score"] = (100 * (1 - w.rank(pct=True))).round(1)

    s["scoreable"] = (
        (s["enrollment"] >= MIN_ENROLLMENT)
        & (s["transparency_grade"] != "F")
        & (s["modules_reported"] >= 2)
    )
    s.loc[~s["scoreable"], "safety_score"] = np.nan

    flags = []
    for _, r in s.iterrows():
        f = []
        if r.get("enrollment", 0) and r["enrollment"] < 300:
            f.append("low_enrollment_shrunk")
        if not r["scoreable"]:
            f.append("insufficient_data")
        flags.append(",".join(f))
    s["flags"] = flags
    s["method_version"] = METHOD_VERSION
    s["school_year"] = school_year

    out_cols = ["COMBOKEY", "school_year", "enrollment", "n_serious", "n_moderate",
                "n_minor", "serious_share", "serious_per_1k", "moderate_per_1k",
                "safety_score", "transparency_grade", "scoreable", "flags",
                "method_version"]
    return s[out_cols].rename(columns={"COMBOKEY": "nces_school_id"})


# ----------------------------------------------------------------------
# Orchestration (called from cli.py)
# ----------------------------------------------------------------------

def list_columns(data_dir: str) -> None:
    df = load_crdc_dir(data_dir)
    print(f"Merged: {len(df):,} schools, {df.shape[1]:,} columns\n")
    for cat, patterns in COLUMN_MAP.items():
        print(f"{cat}: {find_columns(df, patterns)}")


def process(data_dir: str, out_dir: str, school_year: str):
    print("Loading CRDC files…")
    df = load_crdc_dir(data_dir)
    print(f"Merged: {len(df):,} schools, {df.shape[1]:,} columns\n")

    print("Normalizing…")
    incidents, wide = normalize(df, school_year)

    print("\nScoring…")
    scores = compute_scores(wide, df, school_year)

    os.makedirs(out_dir, exist_ok=True)
    incidents_path = os.path.join(out_dir, "incidents_normalized.csv")
    scores_path = os.path.join(out_dir, "scores.csv")
    incidents.to_csv(incidents_path, index=False)
    scores.to_csv(scores_path, index=False)

    ok = scores["scoreable"].sum()
    print(f"\nDone. {len(scores):,} schools; {ok:,} scoreable "
          f"({100 * ok / max(len(scores), 1):.1f}%).")
    print(f"Wrote {incidents_path} and {scores_path}")
    return incidents_path, scores_path
