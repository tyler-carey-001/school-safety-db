"""Tests for the peer cohort behind the METHOD_VERSION 1.0.0 transparency grade.

The bug class these guard against is the one 1.0.0 exists to fix: a grade that
looks like it measures credibility while actually measuring something else.
v0.2.0 graded on "did CRDC ship three modules", which was true for 94.4% of the
database, and assigned D and E from no code path at all.
"""

import numpy as np
import pandas as pd

from school_safety_db.pipeline import peers


def cohort(n=400, level="high", enrollment=800, rate=10.0):
    """A synthetic cohort big enough to fill the rolling window's min_periods."""
    return pd.DataFrame(
        {
            "level": level,
            "enrollment": float(enrollment),
            "rate": rate,
            "reported": 1.0,
            "is_virtual": False,
        },
        index=[f"{i:012d}" for i in range(n)],
    )


# ------------------------------------------------------------------ levels


def test_school_level_buckets_by_highest_grade_served():
    s = pd.Series(["05", "08", "12", "KG", "PK", "06", "09"])
    low = pd.Series(["KG", "06", "09", "KG", "PK", "06", "09"])
    assert list(peers.school_level(s, low)) == [
        "elementary",
        "middle",
        "high",
        "elementary",
        "elementary",
        "middle",
        "high",
    ]


def test_unresolvable_grade_codes_become_other():
    """UG/AE/M/NULL are adult-ed, ungraded and vocational programs. They get no
    peer group, which is what stops them being accused — an earlier draft
    pooled them into one cohort with a flat 34/1,000 reference rate and handed
    a D to twelve 90-150 student adult transition programs."""
    s = pd.Series(["UG", "AE", "M", None, "ZZ"])
    assert set(peers.school_level(s, pd.Series(["PK"] * 5))) == {"other"}


def test_k6_schools_are_compared_with_elementary_schools():
    """Method 1.1.0. Bucketing on the highest grade alone held every K-6 to a
    middle-school bar and graded 28% of them D or E, against 1% of K-5s."""
    low = pd.Series(["PK", "KG", "03", "04", "05", "06", None])
    high = pd.Series(["06"] * 7)
    assert list(peers.school_level(high, low)) == ["elementary"] * 3 + ["middle"] * 4


def test_k8_schools_get_their_own_cohort():
    """Method 1.1.0. A K-8 has elementary and middle grades, so neither bar fits.
    A late or unknown start is a middle school; K-5 and K-12 do not move."""
    low = pd.Series(["PK", "KG", "03", "04", "06", None, "KG", "KG"])
    high = pd.Series(["08", "07", "08", "08", "08", "08", "05", "12"])
    assert list(peers.school_level(high, low)) == ["k-8"] * 3 + ["middle"] * 3 + ["elementary", "high"]


def test_k8_cohort_gets_a_bar_from_k8_schools_only():
    k8 = cohort(n=200, level="k-8", rate=8.0)
    middle = cohort(n=200, level="middle", rate=20.0)
    middle.index = "m" + middle.index
    rates = peers.peer_reference_rates(pd.concat([k8, middle]))
    assert set(rates[k8.index]) == {8.0}
    assert set(rates[middle.index]) == {20.0}


def test_other_level_gets_no_reference_rate():
    frame = cohort(n=200, level="other")
    assert peers.peer_reference_rates(frame).isna().all()


# ------------------------------------------------------------ reference rate


def test_reference_rate_is_the_quantile_of_reporting_peers_only():
    """Silent peers must not drag the bar down — otherwise a cohort where most
    schools report nothing sets a bar near zero and nobody in it can ever be
    flagged. That self-reference is exactly the v0.2.0 defect."""
    frame = cohort(n=400, rate=20.0)
    frame.iloc[:200, frame.columns.get_loc("rate")] = 0.0  # half the cohort silent

    R = peers.peer_reference_rates(frame)
    assert np.isclose(R.dropna().iloc[0], 20.0), "silent peers must be excluded"


def test_reference_rate_is_deterministic_under_row_shuffle():
    """Pages regenerate on every deploy, so a school whose grade flips because
    an enrollment tie broke differently would show up as random churn. Ties are
    common, so the sort must be (enrollment, id) and never enrollment alone."""
    frame = cohort(n=300)
    frame["enrollment"] = 500.0  # every enrollment identical: all ties
    frame["rate"] = np.linspace(1, 40, len(frame))

    a = peers.peer_reference_rates(frame)
    shuffled = frame.sample(frac=1.0, random_state=7)
    b = peers.peer_reference_rates(shuffled).reindex(a.index)

    pd.testing.assert_series_equal(a, b)


def test_virtual_schools_are_excluded_from_the_baseline_but_still_rated():
    """A cyber charter has no campus, so its zero is genuine and must not drag
    the cohort down. It still gets a reference rate — and still lands in E at
    scale — because the page has to say something about it."""
    frame = cohort(n=400, rate=20.0)
    frame.iloc[:150, frame.columns.get_loc("is_virtual")] = True
    frame.iloc[:150, frame.columns.get_loc("rate")] = 0.0

    R = peers.peer_reference_rates(frame)
    assert R.notna().all(), "virtual schools must still receive a reference rate"
    assert np.isclose(R.iloc[0], 20.0), "virtual zeros must not lower the bar"


# ------------------------------------------------------------------ grading


def graded(**overrides):
    row = {
        "enrollment": 1000.0,
        "total_incidents": 0.0,
        "categories_reported": 14,
        "rate": 0.0,
        "peer_reference_rate": 10.0,
    }
    row.update(overrides)
    return peers.transparency_grade(pd.DataFrame([row]), full_completeness=14).iloc[0]


def test_all_six_letters_are_reachable():
    """The structural failure in v0.2.0 was not a wrong threshold — D and E
    were assigned by no code path at all."""
    assert graded(rate=20.0)["transparency_grade"] == "A"
    assert graded(rate=20.0, categories_reported=12)["transparency_grade"] == "B"
    assert graded(enrollment=200.0)["transparency_grade"] == "C"  # shortfall 2 < 3
    assert graded(enrollment=400.0)["transparency_grade"] == "D"  # shortfall 4
    assert graded(enrollment=2000.0)["transparency_grade"] == "E"  # shortfall 20
    assert graded(categories_reported=0)["transparency_grade"] == "F"


def test_a_small_school_reporting_zero_is_never_accused():
    """At small enrollments a genuine zero is common, so the grade caps at C —
    'not evidence of safety' — rather than calling the record implausible."""
    for enrollment in (25.0, 60.0, 120.0, 149.0):
        g = graded(enrollment=enrollment)["transparency_grade"]
        assert g == "C", f"{enrollment} students graded {g}"


def test_reporting_one_incident_does_not_buy_a_pass():
    """Anti-gaming. Once the cutoffs are published, 'report one and pass' would
    be an exploit if the test keyed on total == 0. It keys on the ratio, so a
    token filing against a large expectation grades the same as silence."""
    silent = graded(enrollment=2000.0, total_incidents=0.0, rate=0.0)
    token = graded(enrollment=2000.0, total_incidents=1.0, rate=0.5)
    assert silent["transparency_grade"] == token["transparency_grade"] == "E"


def test_reporting_in_line_with_peers_keeps_the_base_grade():
    assert graded(total_incidents=10.0, rate=10.0)["transparency_grade"] == "A"
    # A quarter of the peer bar is the documented pass mark.
    assert graded(total_incidents=3.0, rate=3.0)["transparency_grade"] == "A"


def test_untestable_but_silent_is_capped_not_passed():
    """No peer group (unresolvable level) means we cannot call a zero
    implausible — but silence is still not evidence of safety. Without this
    ~2,400 schools kept an A on a technicality."""
    g = graded(peer_reference_rate=np.nan)
    assert g["transparency_grade"] == "C"
    assert bool(g["silent_record"]) is True


def test_untestable_and_reporting_keeps_its_grade():
    g = graded(peer_reference_rate=np.nan, total_incidents=25.0, rate=25.0)
    assert g["transparency_grade"] == "A"
    assert bool(g["silent_record"]) is False


def test_cutoff_boundaries_are_where_the_methodology_page_says():
    """These exact numbers are published on /methodology. Changing one here
    without changing it there makes the page a lie."""
    # ratio exactly at the pass mark -> not under-reporting
    assert graded(total_incidents=2.5, rate=2.5)["transparency_grade"] == "A"
    # shortfall exactly 3 -> D, exactly 10 -> E
    assert graded(enrollment=300.0)["transparency_grade"] == "D"
    assert graded(enrollment=1000.0)["transparency_grade"] == "E"


def test_silent_record_flag_matches_what_the_grade_acted_on():
    """A school can sit below the absolute silence threshold yet still have
    reported proportionally to a low-bar cohort. Flagging that as silent while
    grading it A contradicts its own page."""
    g = graded(total_incidents=1.0, rate=0.5, peer_reference_rate=1.0)
    assert g["transparency_grade"] == "A"
    assert bool(g["silent_record"]) is False
