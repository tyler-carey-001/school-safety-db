"""The checked-in sample (fixtures/sample.sql) must stay loadable and coherent.

`make up`, `make dev` and CI all depend on it, so a schema change that breaks
the fixture should fail here, not in a Docker build.
"""

import pytest

from school_safety_db.pipeline import seed
from school_safety_db.web import queries


@pytest.fixture
def sample(conn):
    seed.seed_reference_tables(conn)
    seed.load_sample(conn)
    return conn


def test_sample_loads_into_current_schema(sample):
    counts = {
        t: sample.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("schools", "incidents", "scores", "geo_rankings")
    }
    assert 150 <= counts["schools"] <= 300
    assert counts["incidents"] > counts["schools"]
    assert counts["scores"] > 0 and counts["geo_rankings"] > 0


def test_sample_spans_three_states_with_whole_districts(sample):
    states = {r[0] for r in sample.execute("SELECT DISTINCT state FROM schools")}
    assert states == {"NV", "RI", "DE"}
    # Every district ranking row's school count matches the schools present,
    # so a district page never claims schools it can't list.
    for lea, n in sample.execute("SELECT geo_key, n_schools FROM geo_rankings WHERE level='district'"):
        present = sample.execute(
            "SELECT COUNT(*) FROM scores sc JOIN schools s USING (nces_school_id) WHERE s.nces_lea_id = ?",
            (lea,),
        ).fetchone()[0]
        assert present == n, lea


def test_sample_has_both_scoreable_and_withheld_schools(sample):
    # The demo should show the core trust behavior: some schools get a score,
    # others are withheld instead of being called safe.
    vals = {r[0] for r in sample.execute("SELECT DISTINCT scoreable FROM scores")}
    assert vals == {0, 1}
    assert (
        sample.execute(
            "SELECT COUNT(*) FROM scores WHERE scoreable = 0 AND safety_score IS NOT NULL"
        ).fetchone()[0]
        == 0
    )


def test_sample_schools_produce_full_reports(sample):
    ids = [r[0] for r in sample.execute("SELECT nces_school_id FROM scores ORDER BY nces_school_id LIMIT 5")]
    for nces_id in ids:
        report = queries.get_school_report(sample, nces_id)
        assert report is not None, nces_id


def test_load_sample_refuses_a_populated_db(sample):
    with pytest.raises(RuntimeError, match="already has schools"):
        seed.load_sample(sample)
