"""Peer comparison behind the transparency grade (METHOD_VERSION 1.1.0).

What was wrong with 0.2.0
-------------------------
The grade was `np.select` on `modules_reported` — a count of how many of the
three severity-tier rollups were non-NaN. CRDC ships all three for nearly every
school, so **94.4% of the database was an A**, including 30,704 schools that
reported zero incidents in every category while being published as scoreable
with an average safety score of 77.5. `D` and `E` were assigned by no code path
at all. The one check that could demote a school compared it to *its own
district's mean*, which is self-referential: a district where nobody reports
has a near-zero expectation, so none of its schools can ever be flagged. Puerto
Rico is a single LEA, so the check was mathematically dead across the territory
and all 843 of its scored schools held an A.

What replaces it
----------------
Each school is compared to the ~1,500 schools nearest it in enrollment that
teach the same grade levels, **nationally**. Within that group we look only at
schools that reported something, and take the 25th percentile of their incident
rate — the rate of a *low*-reporting peer, not a typical one. Multiplied by the
school's own enrollment that gives `expected_incidents`: what a low-reporting
school its size would have filed.

The cohort is deliberately **not** conditioned on state. Measured share of
schools reporting nothing: GA 13.1%, NC 13.3%, NY 48.3%, TX 56.6%, ME 71.8%,
PR 96.2%. A state-conditional baseline would declare Puerto Rico's 96% silence
normal *for Puerto Rico* and hand those schools an A again. CRDC is one federal
instrument with one set of definitions, so a state effect is a reporting effect,
not a definitional one — and surfacing it is the entire point of the site.

Framing: evidentiary strength, not accusation
---------------------------------------------
"Is this school lying?" is unprovable for any individual school and is a
liability to publish. "Does this record support a claim of safety?" is provable
and produces the same distribution. So a school that reported essentially
nothing can never earn an A — it has produced no evidence of safety — but a
small one is never called implausible either, because at small enrollments a
genuine zero is common.

Two consequences fall out of that, and both are load-bearing:

* A silent record is capped at C **even when the test cannot run** (no
  resolvable grade level, no enrollment, too small a cohort). We can decline to
  accuse without pretending silence is evidence. Without this, ~2,400 schools
  kept an A on an untestable technicality.
* `D`/`E` require a real peer group. Schools whose `grade_high` doesn't resolve
  (`UG`, `AE`, `M`, NULL — adult transition programs, vocational centers,
  special-education centers) get no peer group and therefore no accusation.
  An earlier draft pooled them into one `other` cohort, which produced a single
  flat reference rate of 34/1,000 and handed a D to twelve 90-150 student adult
  programs. That is the failure mode this module exists to avoid.

Calibration is stored, not frozen
---------------------------------
Every threshold here was fit on the 2021-22 collection. `scores` keeps
`peer_reference_rate`, `expected_incidents` and `reported_ratio` per row so a
later year is diffable rather than silently re-baselined.
"""

import re

import numpy as np
import pandas as pd

# Cohort shape. A rolling window rather than enrollment bands: bands put a
# cliff at 799/800 students that cannot be defended on a methodology page.
PEER_WINDOW = 1500
PEER_QUANTILE = 0.25  # 25th pct of REPORTING peers — a deliberately low bar
PEER_MIN_PERIODS = 50
SILENT_RATE = 1.0  # incidents per 1,000 below which a record is "silent"

# Grade thresholds. Published verbatim on /methodology — changing one here
# without changing it there makes the page a lie.
UNDER_RATIO = 0.25  # reported < a quarter of a low-reporting peer
D_SHORTFALL = 3.0  # peers its size normally report at least this many
E_SHORTFALL = 10.0
MIN_TESTABLE_ENROLLMENT = 25

# Completeness. 17 categories carry severity_tier >= 1, but DISRUPTION,
# DRUGS_ALCOHOL and THEFT_MINOR are never present in the CRDC load, so 14 is
# the practical maximum. Derived at runtime rather than hardcoded so a future
# collection that adds them doesn't silently cap everyone at B.
FULL_COMPLETENESS_FALLBACK = 14
B_MIN_CATEGORIES = 11

# Fully-virtual schools have no campus, so a genuine zero is expected. They are
# excluded from the BASELINE so they don't drag the cohort's reference rate
# down, but they are still graded (and still land in E at scale). NCES's
# school_type has no virtual flag in the current CCD load — only Regular,
# Alternative, Special Education and Career/Technical — so this matches on
# name. Replace with a real flag when ccd.py loads one.
VIRTUAL_NAME_RE = re.compile(r"\b(?:virtual|cyber|online|e-?school|connections academy)\b", re.I)

# A school that starts at this grade or below runs "from the early grades": it is
# elementary if it ends at grade 6, and K-8 if it ends at grade 7 or 8.
EARLY_START_MAX = 3

_GRADE_ORD = {"PK": -1, "KG": 0, **{f"{i:02d}": i for i in range(1, 14)}}


def school_level(grade_high: pd.Series, grade_low: pd.Series) -> pd.Series:
    """Single-bucket level from the highest grade served, with two exceptions.

    A school that ends at grade 6 is `elementary` if it starts at grade 3 or
    below, and `middle` otherwise (method 1.1.0). 1.0.0 looked at the highest
    grade alone, so every K-6 was held to a middle-school bar. In 2021-22 K-6
    schools reported like K-5 schools (25th percentile of reporters 7.1 vs 5.9
    incidents per 1,000, against 19.9 for 6-8 schools), and 27% of them were
    graded D or E against about 1% of K-5s. Schools running 4-6 or 5-6 sit
    between the two groups and stay `middle`, as does an unknown lowest grade.

    A school that starts at grade 3 or below and ends at grade 7 or 8 is `k-8`,
    its own group (also 1.1.0). It has both elementary and middle grades, so
    neither bar fits: held to the middle one, 29% of K-8s were graded D or E
    once the K-6s had left that group, against 21% with their own.

    Deliberately NOT the same as `web.queries.SCHOOL_LEVELS`, which is
    multi-membership ("serves this level") for the search filter — a K-12 shows
    up there under all three. A school needs exactly one comparison cohort, so
    this picks one. Do not "fix" the divergence by merging them.

    Unresolvable codes (UG/AE/M/NULL) become `other`, which gets no peer group
    and therefore no plausibility test at all.
    """
    ord_hi = grade_high.map(_GRADE_ORD)
    level = pd.Series("other", index=grade_high.index, dtype=object)
    level[ord_hi <= 5] = "elementary"
    level[(ord_hi >= 6) & (ord_hi <= 8)] = "middle"
    level[ord_hi >= 9] = "high"
    early_start = grade_low.map(_GRADE_ORD) <= EARLY_START_MAX
    level[early_start & (ord_hi == 6)] = "elementary"
    level[early_start & ord_hi.isin([7, 8])] = "k-8"
    return level


def peer_reference_rates(
    frame: pd.DataFrame,
    *,
    window: int = PEER_WINDOW,
    quantile: float = PEER_QUANTILE,
    min_periods: int = PEER_MIN_PERIODS,
) -> pd.Series:
    """Reference rate R per school: incidents/1,000 at `quantile` among the
    reporting schools in a rolling enrollment window of same-level peers.

    `frame` needs columns: level, enrollment, rate, reported (bool), and
    is_virtual (bool). Index must be the school id.

    Determinism matters more than it looks: pages regenerate on every deploy,
    so a school that flips grade because a tie broke differently would show as
    random churn. Sorting is by (enrollment, index) — enrollment ties are very
    common — and the result is reindexed back to the caller's order.
    """
    out = pd.Series(np.nan, index=frame.index, dtype=float)

    for level, group in frame.groupby("level"):
        if level == "other":
            continue  # no meaningful cohort -> no reference rate -> no test

        baseline = group[
            (group["enrollment"] >= MIN_TESTABLE_ENROLLMENT)
            & group["reported"].notna()
            & ~group["is_virtual"]
        ]
        # Stable, explicit tie-break. mergesort is the stable kind in pandas.
        baseline = baseline.sort_index().sort_values("enrollment", kind="mergesort")
        if len(baseline) < min_periods:
            continue

        reporting_only = baseline["rate"].where(baseline["rate"] > SILENT_RATE)
        curve = reporting_only.rolling(window, center=True, min_periods=min_periods).quantile(quantile)
        # The window's first/last rows can still be NaN; carry the nearest
        # computed value outward rather than leaving those schools untestable.
        curve = curve.ffill().bfill()
        if curve.isna().all():
            continue

        # Interpolate onto EVERY school in the level, including the virtual and
        # sub-minimum ones excluded from the baseline, so they are still graded.
        targets = group[group["enrollment"].notna()]
        out.loc[targets.index] = np.interp(
            targets["enrollment"].to_numpy(dtype=float),
            baseline["enrollment"].to_numpy(dtype=float),
            curve.to_numpy(dtype=float),
        )

    return out


def transparency_grade(frame: pd.DataFrame, full_completeness: int) -> pd.DataFrame:
    """Grade every school, returning the grade plus the numbers behind it.

    `frame` needs: enrollment, total_incidents (may be NaN), categories_reported,
    rate, peer_reference_rate.

    Returns columns: transparency_grade, expected_incidents, reported_ratio,
    shortfall, silent.
    """
    enrollment = frame["enrollment"]
    total = frame["total_incidents"]
    k = frame["categories_reported"]
    R = frame["peer_reference_rate"]

    expected = R * enrollment / 1000.0
    ratio = frame["rate"] / R
    shortfall = (expected - total.fillna(0)).clip(lower=0)

    base = pd.Series("C", index=frame.index, dtype=object)
    base[k >= B_MIN_CATEGORIES] = "B"
    base[k >= full_completeness] = "A"
    base[k.fillna(0) < 1] = "F"

    silent = frame["rate"].isna() | (frame["rate"] < SILENT_RATE)
    testable = enrollment.notna() & (enrollment >= MIN_TESTABLE_ENROLLMENT) & R.notna() & (R > 0)
    under = testable & (ratio < UNDER_RATIO)

    grade = base.copy()
    # Untestable but silent: cap, never accuse. A record with nothing in it is
    # not evidence of safety even when we cannot build a peer group for it.
    capped = (~testable) & silent & base.isin(["A", "B"])
    grade[capped] = "C"
    # Testable and under the bar: cap at C, then escalate on absolute shortfall.
    grade[under & base.isin(["A", "B"])] = "C"
    grade[under & (shortfall >= D_SHORTFALL)] = "D"
    grade[under & (shortfall >= E_SHORTFALL)] = "E"
    grade[base == "F"] = "F"

    # `silent_record` is what the GRADE acted on, not the raw rate test. A
    # school can sit below SILENT_RATE in absolute terms and still have
    # reported proportionally to a cohort whose own bar is very low — 13
    # schools do. Flagging those as silent while grading them A contradicts
    # the page they appear on, and makes "no scoreable school is flagged
    # silent" un-assertable. Tie the flag to the outcome instead.
    return pd.DataFrame(
        {
            "transparency_grade": grade,
            "expected_incidents": expected,
            "reported_ratio": ratio,
            "shortfall": shortfall,
            "silent_record": capped | under,
        }
    )


def peer_cohort_label(level: pd.Series, enrollment: pd.Series) -> pd.Series:
    """Human-readable cohort, e.g. 'high|~1200'. Stored per row so a page can
    say which comparison group produced the number."""
    rounded = (enrollment / 100).round() * 100
    return level.astype(str) + "|~" + rounded.fillna(0).astype(int).astype(str)


def is_virtual_name(names: pd.Series) -> pd.Series:
    """Name-based virtual detection — see VIRTUAL_NAME_RE for why it is a name
    match and not a flag."""
    return names.fillna("").str.contains(VIRTUAL_NAME_RE)
