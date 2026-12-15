"""Deterministic (non-AI) verdict-sentence generation.

The prototype (school-safety-page.jsx) hardcoded a verdict sentence per demo
school. This generates the same kind of sentence from the actual computed
fields (scoreable, transparency_grade, serious_per_1k vs. peers) so every
real school gets a truthful, template-driven verdict instead of invented
prose — the "why no score" copy below is reused near-verbatim from the
prototype since it was already carefully worded.
"""

WHY_NO_SCORE = (
    'We never grade a non-reporter as "safe." When a school reports far less '
    "than similar peers while enrollment suggests otherwise, we withhold the "
    "score and flag the data instead of guessing."
)


def _relative_word(rate: float, peer_rate: float | None) -> str:
    if peer_rate is None or peer_rate == 0:
        return "in line with"
    ratio = rate / peer_rate
    if ratio <= 0.7:
        return "well below"
    if ratio <= 0.95:
        return "slightly below"
    if ratio <= 1.15:
        return "in line with"
    if ratio <= 1.5:
        return "slightly above"
    return "well above"


# Shown in the "Why no score?" box by BOTH renderers (pipeline/static_pages.py
# and frontend/src/pages/SchoolReportPage.jsx keep their own copies in step;
# tests/unit/test_static_pages.py checks the shared phrases). The verdict
# sentence above the box is the short version; the box carries the detail.
NO_SCORE_NOT_UNSAFE = "No score does not mean the school is unsafe."

NO_RECORD = (
    "We have no federal incident record for this school. That is a gap in the "
    "data, not something the school did, and it says nothing about safety."
)


def build_verdict(scores: dict | None, district_avg: float | None, state_avg: float | None) -> str:
    if scores is None:
        return NO_RECORD

    if not scores.get("scoreable"):
        grade = scores.get("transparency_grade")
        # Describe the RECORD, never the school. "This school is hiding
        # incidents" is a claim the data cannot support for any individual
        # school and a liability to publish. See pipeline/peers.py on
        # evidentiary framing. Plain words on purpose: these sentences are
        # read by worried parents, often through a translator.
        if grade in ("D", "E"):
            return (
                "This school reported far fewer incidents than similar schools, so we give no safety score."
            )
        if grade == "C":
            return "This school reported almost no incidents, so we give no safety score."
        if grade in ("A", "B"):
            # scoreable = enrollment >= MIN_ENROLLMENT and grade in (A, B), so
            # an unscored A/B is always the enrollment floor, not the reporting.
            return "This school has too few students on record to score fairly."
        return "This school's record is too incomplete for a safety score."

    rate = scores.get("serious_per_1k")
    grade = scores.get("transparency_grade")
    peer_rate = district_avg if district_avg is not None else state_avg
    peer_label = "district" if district_avg is not None else "state"

    if rate is None:
        return "Serious-incident data for this school is limited for this collection year."

    rel = _relative_word(rate, peer_rate)
    grade_clause = {
        "A": "and the school reported in every federal category.",
        "B": "and the school reported in most federal categories, with a few left blank.",
    }.get(grade, "though reporting completeness for this school is limited.")

    return f"This school's serious-incident rate is {rel} the {peer_label} average, {grade_clause}"
