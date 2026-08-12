"""Tests for the LLM-drafted editorial pipeline.

The only thing worth testing hard here is the verifier. The prompt asks the
model not to invent numbers; `verify_draft` is what actually stops one reaching
a page. Every test below is an attempt to slip a fabricated figure past it.

The generation call itself is not tested — it needs a live API key and a real
model, and mocking it would test the mock. What IS tested is that a draft
containing anything not in the fact set gets rejected.
"""

import sqlite3
from pathlib import Path

import pytest

from school_safety_db.pipeline import editorial

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "schema.sqlite.sql"

FACTS = {
    "state": "NV",
    "state_name": "Nevada",
    "year": "2021-22",
    "n_schools": 769,
    "n_scored": 543,
    "n_doubtful": 43,
    "doubtful_pct": 5.6,
    "national_doubtful_pct": 11.3,
    "n_districts": 20,
    "n_rankable_districts": 8,
    "safest_districts": [
        {"district": "WASHOE COUNTY SCHOOL DISTRICT", "percentile": 36,
         "n_scoreable": 96, "n_schools": 119},
    ],
}


def test_a_draft_using_only_real_numbers_passes():
    text = (
        "<p>Nevada has 769 public schools in the 2021-22 collection. "
        "We publish a safety score for 543 of them. "
        "Washoe County School District ranks safer than 36% of ranked districts, "
        "with 96 of its 119 schools scoreable.</p>"
    )
    assert editorial.verify_draft(text, FACTS) == []


def test_a_fabricated_incident_count_is_caught():
    """The failure this whole module exists to prevent."""
    text = "<p>Nevada schools reported 1,847 incidents last year.</p>"
    assert "1,847" in editorial.verify_draft(text, FACTS)


def test_a_plausible_but_uncomputed_derivation_is_caught():
    """The subtle case: 769 - 543 = 226 is arithmetically true and we never
    computed it, so it isn't in the fact set and must not appear."""
    text = "<p>That leaves 226 schools without a published score.</p>"
    assert "226" in editorial.verify_draft(text, FACTS)


def test_a_wrong_percentage_is_caught():
    text = "<p>About 8.2% of Nevada schools have doubtful reporting.</p>"
    assert "8.2" in editorial.verify_draft(text, FACTS)


def test_comma_formatting_does_not_trigger_a_false_positive():
    """The model formats for readability; 18539 and 18,539 are the same fact."""
    facts = {**FACTS, "n_schools": 18539, "safest_districts": []}
    assert editorial.verify_draft("<p>18,539 schools.</p>", facts) == []


def test_rounding_a_real_percentage_does_not_trigger_a_false_positive():
    """5.6% written as 6% in prose is the same fact, not a fabrication."""
    assert editorial.verify_draft("<p>About 6% of schools.</p>", FACTS) == []


def test_a_hallucinated_district_name_is_caught():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    conn.execute(
        "INSERT INTO schools (nces_school_id, nces_lea_id, name, district_name, state) "
        "VALUES ('320048000001', '3200480', 'A School', 'WASHOE COUNTY SCHOOL DISTRICT', 'NV')"
    )
    conn.commit()
    try:
        # The real district is in the DB -> not flagged.
        assert editorial.verify_district_names(
            "<p>Washoe County School District leads.</p>", FACTS, conn
        ) == []

        # A smoothed name that doesn't exist -> flagged.
        invented = {**FACTS, "safest_districts": [
            {"district": "Reno Unified School District", "percentile": 40,
             "n_scoreable": 5, "n_schools": 6},
        ]}
        assert editorial.verify_district_names(
            "<p>Reno Unified School District leads.</p>", invented, conn
        ) == ["reno unified school district"]
    finally:
        conn.close()


def test_allowed_numbers_stays_small():
    """A guard on the guard: the verifier is only meaningful if the allowed set
    is tight. If someone widens the fact set until nearly any number passes,
    verification becomes theatre."""
    allowed = editorial.allowed_numbers(FACTS)
    assert len(allowed) < 60, f"allowed set has grown to {len(allowed)} entries"
    # Numbers that are plausible in this domain but not in the facts must fail.
    for invented in ("1847", "226", "8.2", "412", "99"):
        assert invented not in allowed, invented


def test_prompt_carries_the_no_invented_numbers_rule():
    """If the instruction is ever edited away, the verifier still catches
    fabrications — but the rejection rate goes up and every run gets more
    expensive. Keep the belt as well as the braces."""
    prompt = editorial.build_user_prompt(FACTS)
    assert "only numbers you may use" in prompt.lower()
    assert "Nevada" in prompt
    assert "769" in prompt
    assert "do not" in editorial.SYSTEM_PROMPT.lower()


def test_prompt_forbids_calling_schools_dangerous():
    """The data measures reporting, not safety. A page that says a district is
    dangerous is both wrong and the fastest route to a defamation problem."""
    assert "dangerous" in editorial.SYSTEM_PROMPT.lower()
    assert "reporting" in editorial.SYSTEM_PROMPT.lower()


# ------------------------------------------------- jurisdictions with no data

NO_DATA_FACTS = {
    "state": "GU", "state_name": "Guam", "year": "2021-22",
    "n_schools": 44, "n_scored": 0, "n_doubtful": 0, "doubtful_pct": 0.0,
    "national_doubtful_pct": 11.3, "n_districts": 1, "n_rankable_districts": 0,
    "safest_districts": [],
}


def test_no_scoreable_data_takes_the_templated_path():
    """Five jurisdictions have zero scoreable schools. Asking a model "which
    districts here are safest" when the answer is "none can be scored" hands
    it a prompt with nothing true to fill — the most reliable way to induce a
    fabricated number. Found by --dry-run before any tokens were spent."""
    assert editorial.has_nothing_to_say(NO_DATA_FACTS) is True
    assert editorial.has_nothing_to_say(FACTS) is False


def test_templated_editorial_needs_no_client_and_verifies_clean():
    text = editorial.render_no_data_editorial(NO_DATA_FACTS)
    assert editorial.verify_draft(text, NO_DATA_FACTS) == []
    assert "44" in text and "Guam" in text
    # Must not imply the schools are unsafe — only that the data can't score them.
    assert "dangerous" not in text.lower()
    assert "statement about the data, not about the schools" in text


def test_draft_state_makes_no_api_call_for_a_no_data_state(tmp_path):
    """client=None would raise if the model path were taken."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    conn.execute(
        "INSERT INTO schools (nces_school_id, nces_lea_id, name, district_name, state) "
        "VALUES ('660000100001', '6600001', 'A School', 'GUAM DOE', 'GU')"
    )
    conn.commit()
    try:
        r = editorial.draft_state(conn, None, "GU", str(tmp_path))
        assert r["templated"] is True and r["verified"] is True
        assert not r["path"].endswith(".REJECTED")
    finally:
        conn.close()


def test_district_counts_are_labelled_as_scored_set_not_total_schools():
    """geo_rankings.n_schools counts schools in the SCORING FRAME, not every
    school in the district (Clark County NV: 373 vs 386). The first real NV
    draft read the bare number as a school count and wrote "Clark County holds
    373 of the state's 769 schools" — comparing a frame count against a full
    count. Every figure was real, so the verifier passed it. The fix is the
    label, not the checker: a semantically-wrong-but-numerically-clean sentence
    is exactly what verify_draft cannot catch."""
    prompt = editorial.build_user_prompt(FACTS)
    assert "scored set" in prompt
    assert "do not" in prompt.lower() and "holds N of the state" in prompt
