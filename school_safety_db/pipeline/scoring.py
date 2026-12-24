"""scoring.py — compute per-school scores from the DATABASE, not from CRDC CSVs.

Why this exists as its own module
---------------------------------
Scoring used to live in `crdc_process.compute_scores()`, taking the wide CRDC
frame straight from the parser. That coupling has two costs:

1. **Re-scoring required an 800MB re-parse.** Any change to the method meant
   re-reading every CRDC module CSV — minutes per iteration, on data that was
   already sitting in SQLite.
2. **Scoring can only see what CRDC ships.** The v2 method needs county FIPS,
   urbanicity locale, and virtual-school flags, none of which are in the CRDC
   offense files. They live in `schools`, populated from NCES EDGE and CCD.

So scoring now reads `incidents ⋈ schools ⋈ school_years` and writes `scores`.
`process-crdc` goes back to being a pure parser.

METHOD_VERSION 1.0.0 — what changed from 0.2.0
-----------------------------------------------
0.2.0 was ported here verbatim from `crdc_process.compute_scores` so the move
could be verified before the formulas changed. That verification passed, and
1.0.0 then replaced the method. The legacy scorer was **deleted** rather than
kept in step: the new method reads `schools.grade_high`, `schools.name` and
`incident_categories.severity_tier` to build a school's peer cohort, none of
which exist in the CRDC frame, so there is nothing left to be at parity with.

Three changes, all driven by the same defect — 0.2.0's transparency grade
measured "did CRDC ship three modules", which was true for 94.4% of the
database, and its one demotion path compared a school to *its own district's
mean*:

1. **The grade is peer-relative** (see pipeline/peers.py). A school is compared
   to the ~1,500 schools nearest it in enrollment that teach the same grades,
   nationally. D and E become reachable; they previously came from no code path
   at all.
2. **Shrinkage targets the peer cohort, not the district.** The district target
   was a no-op for the 6,540 LEAs containing exactly one school — every charter
   shrank toward its own rate.
3. **`safety_score` is ranked within the scoreable pool only.** 0.2.0 ranked
   over all 95,254 schools and then NULLed the unscoreable ones, which left
   ~17% tied at w=0 and capped the observed maximum at 91.4 instead of 100.

`scoreable` now requires grade A or B. A silent record has w≈0 and would
otherwise rank as one of the safest schools in the country, which is the exact
failure this project exists to prevent.

METHOD_VERSION 1.1.0 — what changed from 1.0.0
-----------------------------------------------
Elementary schools that run through grade 6 are compared with elementary
schools instead of middle schools, and K-8 schools get a peer group of their
own. See `peers.school_level`. No threshold,
weight or formula changed, but scores are national percentiles over a pool
whose membership moved, so most scores shift slightly.

The pool
--------
`loader.load_incidents` drops schools CRDC reports on that aren't in our CCD
directory load — 2,756 of them — so this path scores 95,254 schools where the
CSV path scored 98,011. `safety_score` is a percentile over whatever pool is
scored at once, so pool size moves every percentile slightly.
`verify_against_stored()` reports exact fields and percentile drift separately
rather than pretending either is zero.

Enrollment dependency
---------------------
`school_years.enrollment` is currently backfilled by `loader.load_scores` from
CRDC's own Enrollment module, which means `process-crdc` still has to emit
scores.csv even though `compute-scores` supersedes its scoring content. Left
in place deliberately: dropping scores.csv now would leave enrollment with no
loader and this module with nothing to divide by. Phase 1 gives enrollment its
own load path, and scores.csv can be retired then.
"""

import sqlite3

import numpy as np
import pandas as pd

from school_safety_db.pipeline import peers
from school_safety_db.pipeline.crdc_process import (
    MIN_ENROLLMENT,
    SEVERITY,
    SEVERITY_WEIGHT,
    SHRINKAGE_K,
)

# Owned here, not in crdc_process: the method now lives in this module plus
# peers.py, and the CSV parser has no say in it.
METHOD_VERSION = "1.1.0"

# Fields that are pure per-school arithmetic and must reproduce exactly.
# safety_score is excluded on purpose — see the module docstring.
EXACT_FIELDS = (
    "serious_per_1k",
    "moderate_per_1k",
    "serious_share",
    "total_incidents",
    "transparency_grade",
    "scoreable",
)


# ----------------------------------------------------------------------
# Reading
# ----------------------------------------------------------------------


def load_scoring_frame(conn: sqlite3.Connection, school_year: str) -> pd.DataFrame:
    """Rebuild the wide (school x category) frame that scoring operates on.

    Reproduces `crdc_process.normalize()`'s `wide` output exactly: one row per
    school, one column per canonical category, NaN where the school didn't
    report that category. `incidents.count` is already NULL for
    missing/suppressed rows, so a plain pivot preserves the missing-vs-real-zero
    distinction that the whole method depends on — no fillna anywhere in here.

    Categories that exist in the taxonomy but were never loaded (e.g.
    DRUGS_ALCOHOL, which CRDC doesn't collect) come back as all-NaN columns,
    matching what `normalize()` produces when COLUMN_MAP finds no columns.
    """
    incidents = pd.read_sql_query(
        """
        SELECT nces_school_id, category_code, count
        FROM incidents
        WHERE school_year = ?
        """,
        conn,
        params=(school_year,),
    )
    if incidents.empty:
        return pd.DataFrame(columns=["COMBOKEY", "enrollment"])

    wide = incidents.pivot(index="nces_school_id", columns="category_code", values="count")
    wide.columns.name = None

    # Any category in the severity map that never got loaded must still be a
    # column, or the tier sums below would silently drop it.
    for cat in SEVERITY:
        if cat not in wide.columns:
            wide[cat] = np.nan

    enrollment = pd.read_sql_query(
        "SELECT nces_school_id, enrollment FROM school_years WHERE school_year = ?",
        conn,
        params=(school_year,),
    ).set_index("nces_school_id")["enrollment"]

    # grade_low, grade_high and name feed the peer cohort (level) and the virtual-school
    # baseline exclusion. Method 1.0.0 cannot be computed without them, which
    # is also why the legacy CRDC-frame scorer could not be kept in step — the
    # CRDC offense files contain neither.
    directory = pd.read_sql_query(
        "SELECT nces_school_id, name, grade_low, grade_high FROM schools", conn
    ).set_index("nces_school_id")

    wide = wide.join(enrollment).join(directory)
    wide = wide.reset_index().rename(columns={"nces_school_id": "COMBOKEY"})
    return wide


# ----------------------------------------------------------------------
# Scoring — METHOD_VERSION 1.1.0 (peer-relative; see pipeline/peers.py)
# ----------------------------------------------------------------------


def compute_scores(
    wide: pd.DataFrame,
    school_year: str,
    peer_rates: pd.Series | None = None,
) -> pd.DataFrame:
    """Per-school scores from the wide category frame (METHOD_VERSION 1.1.0).

    `wide` needs the category columns plus `COMBOKEY`, `enrollment`,
    `grade_low`, `grade_high` and `name` — the last three come from `schools` and are what the
    peer cohort is built from.

    `peer_rates` overrides the computed reference rate, keyed by COMBOKEY. Only
    for tests: a fixture of three schools cannot fill a 1,500-school rolling
    window, so the cohort has to be injectable to test the grade logic in
    isolation. Production always passes None.
    """
    s = wide.copy()
    s["LEAID"] = s["COMBOKEY"].str[:7]

    tiers = {t: [c for c, tv in SEVERITY.items() if tv == t and c in s] for t in (1, 2, 3)}
    category_cols = [c for tier_cols in tiers.values() for c in tier_cols]
    # The practical maximum, derived rather than hardcoded: three scored
    # categories (DISRUPTION, DRUGS_ALCOHOL, THEFT_MINOR) are never present in
    # the CRDC load, so demanding all 17 would cap every school in the country
    # at B. A future collection that adds them raises this automatically.
    full_completeness = int(s[category_cols].notna().any().sum()) if category_cols else 0

    s["n_serious"] = s[tiers[3]].sum(axis=1, min_count=1)
    s["n_moderate"] = s[tiers[2]].sum(axis=1, min_count=1)
    s["n_minor"] = s[tiers[1]].sum(axis=1, min_count=1)
    s["n_all"] = s[["n_serious", "n_moderate", "n_minor"]].sum(axis=1, min_count=1)

    # severity mix: share of reported incidents that are serious
    s["serious_share"] = np.where(s["n_all"] > 0, s["n_serious"] / s["n_all"], np.nan)

    s["rate"] = 1000 * s["n_all"] / s["enrollment"]
    s["level"] = peers.school_level(s["grade_high"], s["grade_low"])
    s["is_virtual"] = peers.is_virtual_name(s["name"])
    s["reported"] = s["n_all"]

    if peer_rates is not None:
        s["peer_reference_rate"] = s["COMBOKEY"].map(peer_rates).astype(float)
    else:
        s["peer_reference_rate"] = peers.peer_reference_rates(
            s.set_index("COMBOKEY")[["level", "enrollment", "rate", "reported", "is_virtual"]]
        ).to_numpy()

    # ---- Bayesian shrinkage of the serious rate toward the PEER rate ----
    # 0.2.0 shrank toward the school's own district, which is a no-op for the
    # 6,540 LEAs containing exactly one school (every charter) and pure
    # self-reference everywhere else. The peer cohort has neither problem.
    # Serious-only share of the reference rate, computed over believed records
    # so the baseline isn't dragged down by non-reporters.
    believed = s["n_all"].notna() & (s["rate"] > peers.SILENT_RATE)
    serious_share_of_all = (
        s.loc[believed, "n_serious"].sum() / s.loc[believed, "n_all"].sum()
        if believed.any() and s.loc[believed, "n_all"].sum() > 0
        else 0.0
    )
    p_rate = (s["peer_reference_rate"] * serious_share_of_all / 1000.0).fillna(0)
    s["serious_per_1k"] = 1000 * (
        (s["n_serious"].fillna(0) + SHRINKAGE_K * p_rate) / (s["enrollment"] + SHRINKAGE_K)
    )
    s["moderate_per_1k"] = 1000 * s["n_moderate"].fillna(0) / s["enrollment"]

    # ---- Transparency: peer-relative plausibility (v1.0.0) ----
    # Replaces the 0.2.0 check, which compared a school to its OWN district's
    # mean and so could never flag a district (or a whole territory) that was
    # silent as a whole. See pipeline/peers.py for the full rationale.
    s["categories_reported"] = s[category_cols].notna().sum(axis=1) if category_cols else 0

    graded = peers.transparency_grade(
        s.assign(total_incidents=s["n_all"]),
        full_completeness=full_completeness,
    )
    s["transparency_grade"] = graded["transparency_grade"].to_numpy()
    s["expected_incidents"] = graded["expected_incidents"].to_numpy()
    s["reported_ratio"] = graded["reported_ratio"].to_numpy()
    s["silent_record"] = graded["silent_record"].to_numpy()
    s["peer_cohort"] = peers.peer_cohort_label(s["level"], s["enrollment"]).to_numpy()

    # A school we don't believe doesn't get a number. `w` is ~0 for a silent
    # record, so leaving these in the pool ranks them as the SAFEST schools in
    # the country — the precise failure this project exists to prevent, and a
    # C in the corner of the page does not undo a "97/100".
    s["scoreable"] = (s["enrollment"] >= MIN_ENROLLMENT) & s["transparency_grade"].isin(["A", "B"])

    # ---- Safety score 0-100 ----
    w = (
        SEVERITY_WEIGHT[3] * s["serious_per_1k"].fillna(0)
        + SEVERITY_WEIGHT[2] * s["moderate_per_1k"].fillna(0).clip(upper=200)
        + SEVERITY_WEIGHT[1] * (1000 * s["n_minor"].fillna(0) / s["enrollment"]).clip(upper=200)
    )
    # Ranked within the SCOREABLE pool only. 0.2.0 ranked over all 95,254 and
    # then NULLed the unscoreable ones, which left ~17% of the pool tied at
    # w=0 and capped the observed maximum at 91.4 instead of 100.
    s["safety_score"] = np.nan
    pool = s["scoreable"]
    if pool.any():
        s.loc[pool, "safety_score"] = (100 * (1 - w[pool].rank(pct=True))).round(1)

    flags = []
    for _, r in s.iterrows():
        f = []
        if r.get("enrollment", 0) and r["enrollment"] < 300:
            f.append("low_enrollment_shrunk")
        if r["silent_record"]:
            f.append("silent_record")
        if r["categories_reported"] < full_completeness:
            f.append("incomplete_categories")
        if r["is_virtual"]:
            f.append("virtual_school")
        if not r["scoreable"]:
            f.append("insufficient_data")
        flags.append(",".join(f))
    s["flags"] = flags
    s["method_version"] = METHOD_VERSION
    s["school_year"] = school_year

    # total_incidents matches loader.load_scores' definition: the sum of the
    # three tier rollups, NULL only if every module was missing.
    s["total_incidents"] = s[["n_serious", "n_moderate", "n_minor"]].sum(axis=1, min_count=1)

    out_cols = [
        "COMBOKEY",
        "school_year",
        "enrollment",
        "n_serious",
        "n_moderate",
        "n_minor",
        "total_incidents",
        "serious_share",
        "serious_per_1k",
        "moderate_per_1k",
        "safety_score",
        "transparency_grade",
        "scoreable",
        "flags",
        "method_version",
        "peer_reference_rate",
        "expected_incidents",
        "reported_ratio",
        "categories_reported",
        "peer_cohort",
    ]
    return s[out_cols].rename(columns={"COMBOKEY": "nces_school_id"})


# ----------------------------------------------------------------------
# Writing
# ----------------------------------------------------------------------


def upsert_scores(conn: sqlite3.Connection, scores: pd.DataFrame) -> int:
    """Write computed scores. Mirrors loader.load_scores' UPSERT so the two
    write paths can't drift in what they store."""
    df = scores.copy()
    df["scoreable"] = df["scoreable"].astype(bool).astype(int)
    df["flags"] = df["flags"].fillna("")

    rows = df.where(pd.notna(df), None).to_dict("records")
    conn.executemany(
        """
        INSERT INTO scores (
            nces_school_id, school_year, serious_per_1k, moderate_per_1k,
            total_incidents, serious_share, safety_score, transparency_grade,
            scoreable, flags, method_version,
            peer_reference_rate, expected_incidents, reported_ratio,
            categories_reported, peer_cohort
        ) VALUES (
            :nces_school_id, :school_year, :serious_per_1k, :moderate_per_1k,
            :total_incidents, :serious_share, :safety_score, :transparency_grade,
            :scoreable, :flags, :method_version,
            :peer_reference_rate, :expected_incidents, :reported_ratio,
            :categories_reported, :peer_cohort
        )
        ON CONFLICT(nces_school_id, school_year) DO UPDATE SET
            serious_per_1k=excluded.serious_per_1k,
            moderate_per_1k=excluded.moderate_per_1k,
            total_incidents=excluded.total_incidents,
            serious_share=excluded.serious_share,
            safety_score=excluded.safety_score,
            transparency_grade=excluded.transparency_grade,
            scoreable=excluded.scoreable,
            flags=excluded.flags,
            method_version=excluded.method_version,
            peer_reference_rate=excluded.peer_reference_rate,
            expected_incidents=excluded.expected_incidents,
            reported_ratio=excluded.reported_ratio,
            categories_reported=excluded.categories_reported,
            peer_cohort=excluded.peer_cohort,
            computed_at=CURRENT_TIMESTAMP
        """,
        rows,
    )
    conn.commit()
    return len(rows)


# ----------------------------------------------------------------------
# Verification
# ----------------------------------------------------------------------


def verify_against_stored(
    conn: sqlite3.Connection,
    scores: pd.DataFrame,
    tolerance: float = 1e-9,
) -> dict:
    """Diff freshly-computed scores against what's already in the `scores` table.

    The point of the Phase-0 refactor is that moving scoring to the database
    changes nothing. This proves it, per-field, instead of asserting it.

    Returns per-field mismatch counts for EXACT_FIELDS, plus separate
    percentile-drift stats for safety_score (which legitimately moves when the
    ranked pool changes size — see module docstring).
    """
    stored = pd.read_sql_query(
        "SELECT * FROM scores WHERE school_year = ?",
        conn,
        params=(scores["school_year"].iloc[0],),
    ).set_index("nces_school_id")
    fresh = scores.set_index("nces_school_id")

    common = stored.index.intersection(fresh.index)
    result: dict = {
        "stored_rows": len(stored),
        "fresh_rows": len(fresh),
        "compared_rows": len(common),
        "only_in_stored": len(stored.index.difference(fresh.index)),
        "only_in_fresh": len(fresh.index.difference(stored.index)),
        "mismatches": {},
    }

    for field in EXACT_FIELDS:
        a, b = stored.loc[common, field], fresh.loc[common, field]
        if pd.api.types.is_numeric_dtype(b):
            a_num, b_num = pd.to_numeric(a, errors="coerce"), pd.to_numeric(b, errors="coerce")
            # NaN == NaN must count as agreement; a plain != would flag every
            # unscoreable school.
            differs = ~np.isclose(a_num, b_num, rtol=0, atol=tolerance, equal_nan=True)
        else:
            differs = (a.fillna("") != b.fillna("")).values
        result["mismatches"][field] = int(differs.sum())

    scored_both = common[
        stored.loc[common, "safety_score"].notna() & fresh.loc[common, "safety_score"].notna()
    ]
    delta = (fresh.loc[scored_both, "safety_score"] - stored.loc[scored_both, "safety_score"]).abs()
    result["safety_score_drift"] = {
        "compared": len(scored_both),
        "max": float(delta.max()) if len(delta) else 0.0,
        "mean": float(delta.mean()) if len(delta) else 0.0,
        "p99": float(delta.quantile(0.99)) if len(delta) else 0.0,
        "exact": int((delta == 0).sum()),
    }
    result["exact_fields_match"] = all(v == 0 for v in result["mismatches"].values())
    return result


# ----------------------------------------------------------------------
# Orchestration (called from cli.py)
# ----------------------------------------------------------------------


def compute_and_store(
    conn: sqlite3.Connection,
    school_year: str,
    dry_run: bool = False,
    verify: bool = False,
) -> dict:
    wide = load_scoring_frame(conn, school_year)
    if wide.empty:
        return {"schools": 0, "scoreable": 0, "written": 0, "verification": None}

    scores = compute_scores(wide, school_year)

    verification = verify_against_stored(conn, scores) if verify else None
    written = 0 if dry_run else upsert_scores(conn, scores)

    return {
        "schools": len(scores),
        "scoreable": int(scores["scoreable"].sum()),
        "written": written,
        "verification": verification,
    }
