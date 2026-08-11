"""Which generated pages belong in Google's index.

The problem this solves: every school page was generated, every one was in the
sitemap, and nothing anywhere set `noindex`. Thousands of them have no incident
data at all — same explainer copy, same empty table, an em-dash where the score
goes. That is the textbook thin-content/soft-404 pattern, and because Google
scopes those quality signals to a folder, near-empty pages under /schools/ drag
down the good pages sitting beside them.

The predicate is deliberately **"does this page have anything to say"**, not
`scoreable`. Method 1.0.0 makes tens of thousands of schools unscoreable on
purpose — a school that reported nothing gets no safety score — but those pages
still carry real, unique content: the school's identity, its district and city,
what it did and didn't report, and how unusual that is for its size. Those are
among the more interesting pages on the site, not the emptiest. Keying on
`scoreable` would deindex a third of the corpus for saying something true.

It also means the noindex set doesn't churn when the scoring method changes,
which matters operationally: the set of URLs submitted to Google should move
because the data moved, not because a threshold moved.
"""

import sqlite3

ROBOTS_NOINDEX = '<meta name="robots" content="noindex,follow">'


def is_indexable(report: dict) -> bool:
    """True if a school report has content worth indexing.

    `school_year` is None exactly when the school has no `scores` row, which is
    also when `get_school_report` produces an empty mix, no incident rows and
    the "no incident data has been loaded" verdict — i.e. a page whose only
    unique content is its title.

    `follow` is deliberate in ROBOTS_NOINDEX: these pages still link onward to
    their city and district, and that link equity should keep flowing.
    """
    return report.get("school_year") is not None


def indexable_school_ids(conn: sqlite3.Connection) -> set[str]:
    """The same predicate as `is_indexable`, in SQL, for the sitemap.

    Two consumers, one rule. Keeping these as independent hand-written filters
    is how a page ends up noindexed but still submitted in the sitemap (or the
    reverse) — the same class of bug as three copies of a search WHERE clause.
    `tests/unit/test_indexing.py` asserts the two agree row-for-row.
    """
    return {
        r[0]
        for r in conn.execute(
            """
            SELECT s.nces_school_id
            FROM schools s
            WHERE EXISTS (
                SELECT 1 FROM scores sc WHERE sc.nces_school_id = s.nces_school_id
            )
            """
        )
    }


def state_page_keys(conn: sqlite3.Connection) -> list[str]:
    """Every state/territory that gets a /states/{st} page.

    The single source of truth for both the generator and the sitemap. They
    used to disagree: pages came from `geo_rankings WHERE level='state'` (52
    rows — only states with scoreable schools) while the sitemap came from
    `SELECT DISTINCT state FROM schools` (57). The five in the gap — AS, BI,
    GU, MP, VI — were submitted to Google and served a blank page.

    `schools` wins because a state with schools but no rankable ones still has
    a real page to show; `render_state_page` already handles `geo is None`.
    Bureau of Indian Education (BI) in particular is a genuinely useful page.
    """
    return [
        r[0] for r in conn.execute(
            "SELECT DISTINCT state FROM schools WHERE state IS NOT NULL AND state != '' "
            "ORDER BY state"
        )
    ]
