"""ReportCache must be a drop-in for get_school_report.

The static-page generator swapped a 7-queries-per-school path for a bulk
in-memory one. That's only safe if the two produce the same report — a
reimplementation that quietly differs would ship wrong numbers to 102K public
pages with nothing failing. So the substitution is not asserted, it's diffed.
"""

import pytest

from school_safety_db.web import queries

YEAR = "2021-22"


@pytest.fixture
def populated(seeded_schools):
    """Two same-district schools plus the edge cases the cache has to get
    right: a school with no scores row at all, and a category the school
    never reported (which must stay NULL, not become 0)."""
    conn = seeded_schools

    conn.executemany(
        "INSERT INTO schools (nces_school_id, nces_lea_id, name, district_name, state, city, "
        "grade_low, grade_high) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [("030000300001", "0300003", "Unscored Elementary", "Lonely District", "AZ", "Phoenix", "KG", "05")],
    )

    conn.executemany(
        "INSERT INTO incidents (nces_school_id, school_year, source_id, category_code, count, count_status) "
        "VALUES (?, ?, 'CRDC', ?, ?, ?)",
        [
            ("010000100001", YEAR, "ARREST", 8, "reported"),
            ("010000100001", YEAR, "ATTACK_NOWEAPON", 20, "reported"),
            ("010000100001", YEAR, "BULLYING", 5, "reported"),
            ("010000100001", YEAR, "OSS", 40, "reported"),  # tier 0: excluded from rows
            ("010000100001", YEAR, "HOMICIDE", None, "missing"),  # must stay None
            ("010000100002", YEAR, "ARREST", 0, "reported"),
            ("010000100002", YEAR, "ATTACK_NOWEAPON", 0, "reported"),
            ("010000100002", YEAR, "BULLYING", 0, "reported"),
        ],
    )
    conn.executemany(
        "INSERT INTO scores (nces_school_id, school_year, serious_per_1k, moderate_per_1k, "
        "total_incidents, serious_share, safety_score, transparency_grade, scoreable, flags, method_version) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("010000100001", YEAR, 8.0, 20.0, 33, 0.242, 61.5, "A", 1, "", "0.2.0"),
            ("010000100002", YEAR, 0.0, 0.0, 0, None, 91.4, "A", 1, "", "0.2.0"),
        ],
    )
    conn.commit()
    return conn


def test_cached_report_matches_uncached(populated):
    """The load-bearing test. Every school, every field."""
    cache = queries.ReportCache(populated)

    for nces_id in cache.school_ids():
        assert cache.report(nces_id) == queries.get_school_report(populated, nces_id), (
            f"cached report differs from get_school_report for {nces_id}"
        )


def test_cache_covers_every_school_in_the_table(populated):
    n = populated.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    assert len(queries.ReportCache(populated).school_ids()) == n


def test_school_with_no_scores_row(populated):
    """get_school_report returns a report with school_year=None and an empty
    mix rather than None. The cache has to take the same branch."""
    report = queries.ReportCache(populated).report("030000300001")

    assert report is not None
    assert report["school_year"] is None
    assert report["scoreable"] is False
    assert report["safety_score"] is None
    assert report["mix"] == {"serious": 0, "moderate": 0, "minor": 0}
    assert report["rows"] == []
    assert report["perK"] == []
    assert report == queries.get_school_report(populated, "030000300001")


def test_unknown_school_returns_none(populated):
    assert queries.ReportCache(populated).report("999999999999") is None


def test_missing_category_stays_null_not_zero(populated):
    """A reported 0 and an unreported category are different facts, and the
    whole method depends on not conflating them."""
    rows = {r["label"]: r for r in queries.ReportCache(populated).report("010000100001")["rows"]}

    assert rows["Homicide"]["count"] is None
    assert rows["Homicide"]["count_status"] == "missing"
    # a category with no incidents row at all is also None, never 0
    assert rows["Robbery with weapon"]["count"] is None


def test_tier_zero_actions_excluded_from_rows_and_mix(populated):
    """Suspensions are a discipline outcome, not an incident. 40 OSS must not
    appear in the incident table or inflate the mix."""
    report = queries.ReportCache(populated).report("010000100001")

    assert "Out-of-school suspension (action)" not in {r["label"] for r in report["rows"]}
    assert report["mix"] == {"serious": 8, "moderate": 20, "minor": 5}


def test_row_order_matches_uncached(populated):
    """rows are ordered severity_tier DESC, label — the cache rebuilds that
    from a prefetched category list rather than SQL ORDER BY."""
    cached = queries.ReportCache(populated).report("010000100001")["rows"]
    uncached = queries.get_school_report(populated, "010000100001")["rows"]

    assert [r["label"] for r in cached] == [r["label"] for r in uncached]


def test_district_and_state_averages_match_uncached(populated):
    """These are the two aggregates the cache replaces with a single GROUP BY;
    an off-by-one in the grouping key would silently change 102K pages."""
    cached = queries.ReportCache(populated).report("010000100001")["perK"]
    uncached = queries.get_school_report(populated, "010000100001")["perK"]

    assert cached == uncached
    assert {p["name"] for p in cached} == {"This school", "District avg", "State avg"}


def test_verdict_text_matches_uncached(populated):
    """The verdict is generated from scores + both averages; it's the field
    most likely to diverge if any input is subtly wrong."""
    for nces_id in ("010000100001", "010000100002", "030000300001"):
        assert (
            queries.ReportCache(populated).report(nces_id)["verdict"]
            == queries.get_school_report(populated, nces_id)["verdict"]
        )


def test_equal_scores_share_a_rank_and_are_marked_tied(populated):
    """Two schools with the same score must not read as one beating the other."""
    populated.execute("UPDATE scores SET safety_score = 91.4 WHERE nces_school_id = '010000100001'")
    populated.commit()
    cache = queries.ReportCache(populated)

    for nces_id in ("010000100001", "010000100002"):
        rank = cache.report(nces_id)["district_rank"]
        assert rank == {"rank": 1, "total": 2, "tied": True}
        assert rank == queries.get_school_report(populated, nces_id)["district_rank"]


def test_distinct_scores_are_not_tied(populated):
    cache = queries.ReportCache(populated)
    assert cache.report("010000100002")["district_rank"] == {"rank": 1, "total": 2, "tied": False}
    assert cache.report("010000100001")["district_rank"] == {"rank": 2, "total": 2, "tied": False}
