"""Tests for the district URL slug map.

The bug class: a slug map that is either non-deterministic (pages move between
deploys) or non-unique (two districts overwrite each other's page, and the
sitemap advertises a URL whose content belongs to a different district).
"""

import sqlite3
from pathlib import Path

import pytest

from school_safety_db.pipeline.static_pages import district_slug_map, district_url

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "schema.sqlite.sql"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA_PATH.read_text())
    yield c
    c.close()


def add(c, sid, lea, name, state="NV"):
    c.execute(
        "INSERT INTO schools (nces_school_id, nces_lea_id, name, district_name, state) "
        "VALUES (?, ?, ?, ?, ?)",
        (sid, lea, f"School {sid}", name, state),
    )


def test_slug_comes_from_the_name_not_the_id(conn):
    add(conn, "320048000001", "3200480", "Washoe County School District")
    assert district_slug_map(conn)[("NV", "3200480")] == "washoe-county-school-district"
    assert (
        district_url("NV", "washoe-county-school-district") == "/districts/nv/washoe-county-school-district"
    )


def test_same_name_different_leas_get_distinct_slugs(conn):
    """56 real groups do this — California alone has three districts named
    'Discovery Charter District'. Without suffixes they overwrite one another's
    page and the sitemap points at whichever was written last."""
    for i, lea in enumerate(("3200481", "3200482", "3200483")):
        add(conn, f"32004800{i:02d}", lea, "Discovery Charter District")
    slugs = district_slug_map(conn)
    assert len(set(slugs.values())) == 3


def test_a_suffixed_slug_never_steals_a_real_districts_slug(conn):
    """The hazard a base-counter has: districts are commonly named with a
    trailing number. Two 'Fremont Re' districts would make the second
    'fremont-re-2' — which is the genuine slug of 'Fremont Re-2'.

    Not currently triggered by production data (measured: zero collisions
    either way), so this guards a latent case rather than a live bug.
    """
    add(conn, "320048000001", "3200481", "Fremont Re")
    add(conn, "320048000002", "3200482", "Fremont Re")
    add(conn, "320048000003", "3200483", "Fremont Re-2")

    slugs = district_slug_map(conn)
    assert len(set(slugs.values())) == 3, slugs
    # The district actually NAMED "Fremont Re-2" must own that slug.
    assert slugs[("NV", "3200483")] == "fremont-re-2"


def test_slugs_are_scoped_per_state(conn):
    """Jefferson County exists in five states; scoping by state keeps each
    one's natural slug instead of suffixing four of them."""
    add(conn, "320048000001", "3200481", "Jefferson County", state="NV")
    add(conn, "010048000001", "0100481", "Jefferson County", state="AL")
    slugs = district_slug_map(conn)
    assert slugs[("NV", "3200481")] == "jefferson-county"
    assert slugs[("AL", "0100481")] == "jefferson-county"


def test_mapping_is_stable_across_runs(conn):
    """Pages regenerate on every deploy. A slug that moves is a dead link and
    a lost ranking, so ordering must not depend on dict or row iteration."""
    for i, lea in enumerate(("3200481", "3200482", "3200483")):
        add(conn, f"32004800{i:02d}", lea, "Discovery Charter District")
    assert district_slug_map(conn) == district_slug_map(conn)


def test_district_with_no_name_still_gets_a_usable_slug(conn):
    add(conn, "320048000001", "3200481", "")
    slug = district_slug_map(conn)[("NV", "3200481")]
    assert slug and slug != "-"
    assert "3200481" in slug
