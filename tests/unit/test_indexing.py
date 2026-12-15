"""The indexability predicate exists in two forms — Python (for the page's
robots meta) and SQL (for the sitemap). These tests exist because those two
disagreeing is silent and costly: a page carrying `noindex` while still being
submitted in the sitemap, or the reverse.

Same rule as the search WHERE clause in docs/ARCHITECTURE.md: one predicate, one place.
"""

import sqlite3
from pathlib import Path

import pytest

from school_safety_db.pipeline.indexing import (
    indexable_school_ids,
    is_indexable,
    state_page_keys,
)
from school_safety_db.web import queries

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "schema.sqlite.sql"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA_PATH.read_text())
    # Three schools: one scored, one with a score row but unscoreable, one with
    # no score row at all. Only the last is content-free.
    for sid, state, city in (
        ("010000100001", "AL", "Tampa"),
        ("010000100002", "AL", "Tampa"),
        ("320048000367", "NV", "RENO"),
    ):
        c.execute(
            "INSERT INTO schools (nces_school_id, nces_lea_id, name, district_name, state, city) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (sid, sid[:7], f"School {sid[-1]}", "Test District", state, city),
        )
    for sid in ("010000100001", "010000100002"):
        c.execute(
            "INSERT INTO school_years (nces_school_id, school_year, enrollment) "
            "VALUES (?, '2021-22', 500)", (sid,)
        )
    c.execute(
        "INSERT INTO scores (nces_school_id, school_year, safety_score, transparency_grade, "
        "scoreable, total_incidents) VALUES ('010000100001', '2021-22', 80.0, 'A', 1, 12)"
    )
    # Unscoreable but still has a row — must remain indexable: the page still
    # says who the school is and what it did (not) report.
    c.execute(
        "INSERT INTO scores (nces_school_id, school_year, safety_score, transparency_grade, "
        "scoreable, total_incidents) VALUES ('010000100002', '2021-22', NULL, 'E', 0, 0)"
    )
    c.commit()
    yield c
    c.close()


def test_sql_and_python_predicates_agree(conn):
    """The load-bearing test. Every school is classified both ways; any
    disagreement means the sitemap and the robots meta have drifted."""
    sql_side = indexable_school_ids(conn)
    for row in conn.execute("SELECT nces_school_id FROM schools"):
        sid = row[0]
        report = queries.get_school_report(conn, sid)
        assert is_indexable(report) == (sid in sql_side), sid


def test_unscoreable_school_is_still_indexable(conn):
    """Keyed on content, not on `scoreable`. Method 1.0.0 makes tens of
    thousands of schools unscoreable on purpose; those pages still say
    something true and unique, so deindexing them would throw away a third of
    the corpus for no reason."""
    report = queries.get_school_report(conn, "010000100002")
    assert report["scoreable"] is False
    assert is_indexable(report) is True
    assert "010000100002" in indexable_school_ids(conn)


def test_school_with_no_score_row_is_not_indexable(conn):
    report = queries.get_school_report(conn, "320048000367")
    assert report["school_year"] is None
    assert is_indexable(report) is False
    assert "320048000367" not in indexable_school_ids(conn)


def test_home_injection_is_idempotent(tmp_path):
    """Runs from a deploy step, so "twice == once" has to hold. It did not:
    the removal left the newline that followed the end marker while the
    re-insert added another, so the file grew a blank line per run and never
    converged."""
    from school_safety_db.pipeline import seo_pages

    shell = (
        '<!doctype html>\n<html lang="en">\n  <head>\n    <title>x</title>\n'
        '  </head>\n  <body>\n    <div id="root"></div>\n  </body>\n</html>\n'
    )
    (tmp_path / "index.html").write_text(shell)

    outputs = []
    for _ in range(3):
        assert seo_pages.inject_home_content(str(tmp_path), ["AL", "NV"], 100, "2021-22")
        outputs.append((tmp_path / "index.html").read_text())

    assert outputs[0] == outputs[1] == outputs[2]
    assert outputs[0].count(seo_pages.HOME_MARKER_START) == 1
    assert outputs[0].count(seo_pages.HOME_HEAD_START) == 1


def test_home_injection_puts_content_inside_root_not_beside_it(tmp_path):
    """React 18's createRoot().render() replaces the container's CHILDREN on
    mount. Content inside #root is therefore visible to a crawler and cleanly
    discarded on hydration; content beside it would linger under the app."""
    from school_safety_db.pipeline import seo_pages

    (tmp_path / "index.html").write_text(
        '<html><head></head><body><div id="root"></div></body></html>'
    )
    seo_pages.inject_home_content(str(tmp_path), ["NV"], 100, "2021-22")
    out = (tmp_path / "index.html").read_text()

    root_open = out.index('<div id="root">')
    assert out.index(seo_pages.HOME_MARKER_START) > root_open
    assert out.index(seo_pages.HOME_MARKER_END) < out.index("</body>")
    assert "<h1" in out
    assert 'href="/states/nv"' in out


def test_state_page_keys_covers_every_state_with_schools(conn):
    """The orphan-page bug: pages were generated from geo_rankings (states with
    scoreable schools) while the sitemap came from `schools`. The five in the
    gap were submitted to Google and served a blank page."""
    assert state_page_keys(conn) == ["AL", "NV"]

    # NV has no geo_rankings row here at all — it must still get a page.
    ranked = {
        r[0] for r in conn.execute("SELECT state FROM geo_rankings WHERE level='state'")
    }
    assert "NV" not in ranked
    assert "NV" in state_page_keys(conn)
