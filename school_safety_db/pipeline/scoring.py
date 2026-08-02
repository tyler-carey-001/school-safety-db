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

This module is a **verbatim behavioral port of METHOD_VERSION 0.2.0**. Nothing
about the method changes here — that is deliberate, so the refactor can be
verified against the existing `scores` table before v2 touches the formulas.
See `verify_against_stored()`.

The one unavoidable difference from the CSV path: the pool
----------------------------------------------------------
`loader.load_incidents` drops schools CRDC reports on that aren't in our CCD
directory load — 2,756 of them, so this path scores 95,254 schools where the
CSV path scored 98,011. Two consequences, both pool artifacts rather than
method changes, and both measured rather than assumed:

1. `safety_score` is a **percentile rank over whatever pool is scored at
   once**, so a smaller pool moves every percentile slightly (measured against
   the live DB: mean drift 0.18, p99 0.5).
2. Anything computed as a **district aggregate** — the shrinkage target
   `d_rate`, and `exp_all` behind the zero-outlier check — changes for the 619
   districts that lost a member to that filter. Measured: 6,507 schools differ
   on `serious_per_1k` and 27 on `transparency_grade`/`scoreable`, and
   **restricting the comparison to the 86,484 schools in unaffected districts
   gives exactly zero mismatches on all three**. That is the evidence the port
   is verbatim; see `tests/unit/test_scoring.py::
   test_db_scorer_matches_legacy_scorer_field_for_field` for the invariant
   stated without depending on data files.

`verify_against_stored()` reports the exact fields and the percentile drift
separately rather than pretending either is zero.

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

from school_safety_db.pipeline.crdc_process import (
    METHOD_VERSION,
    MIN_ENROLLMENT,
    SEVERITY,
    SEVERITY_WEIGHT,
    SHRINKAGE_K,
)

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

    wide = incidents.pivot(
        index="nces_school_id", columns="category_code", values="count"
    )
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

    wide = wide.join(enrollment)
    wide = wide.reset_index().rename(columns={"nces_school_id": "COMBOKEY"})
    return wide


# ----------------------------------------------------------------------
# Scoring — verbatim port of crdc_process.compute_scores (v0.2.0)
# ----------------------------------------------------------------------

def compute_scores(wide: pd.DataFrame, school_year: str) -> pd.DataFrame:
    """Per-school scores from the wide category frame.

    Behaviorally identical to `crdc_process.compute_scores`; the only
    signature change is that `enrollment` arrives as a column on `wide`
    (from `school_years`) instead of being summed out of CRDC's TOT_ENR_*
    columns by the caller. Comments below are preserved from the original
    because they record why each step is shaped the way it is.
    """
    s = wide.copy()
    s["LEAID"] = s["COMBOKEY"].str[:7]

    tiers = {t: [c for c, tv in SEVERITY.items() if tv == t and c in s] for t in (1, 2, 3)}
    s["n_serious"] = s[tiers[3]].sum(axis=1, min_count=1)
    s["n_moderate"] = s[tiers[2]].sum(axis=1, min_count=1)
    s["n_minor"] = s[tiers[1]].sum(axis=1, min_count=1)
    s["n_all"] = s[["n_serious", "n_moderate", "n_minor"]].sum(axis=1, min_count=1)

    # severity mix: share of reported incidents that are serious
    s["serious_share"] = np.where(s["n_all"] > 0, s["n_serious"] / s["n_all"], np.nan)

    # ---- Bayesian shrinkage of serious rate toward district rate ----
    # NOTE (v2): this is the step that is structurally blind to charters —
    # 6,540 LEAs contain exactly one school, so d_rate is that school's own
    # rate and the shrinkage is a no-op. Preserved verbatim here; replaced in
    # METHOD_VERSION 1.0.0 by a peer model that never references the district.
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

    # total_incidents matches loader.load_scores' definition: the sum of the
    # three tier rollups, NULL only if every module was missing.
    s["total_incidents"] = s[["n_serious", "n_moderate", "n_minor"]].sum(axis=1, min_count=1)

    out_cols = ["COMBOKEY", "school_year", "enrollment", "n_serious", "n_moderate",
                "n_minor", "total_incidents", "serious_share", "serious_per_1k",
                "moderate_per_1k", "safety_score", "transparency_grade", "scoreable",
                "flags", "method_version"]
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
            scoreable, flags, method_version
        ) VALUES (
            :nces_school_id, :school_year, :serious_per_1k, :moderate_per_1k,
            :total_incidents, :serious_share, :safety_score, :transparency_grade,
            :scoreable, :flags, :method_version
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

    scored_both = common[stored.loc[common, "safety_score"].notna()
                         & fresh.loc[common, "safety_score"].notna()]
    delta = (fresh.loc[scored_both, "safety_score"]
             - stored.loc[scored_both, "safety_score"]).abs()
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
