"""Deterministic (non-AI) verdict-sentence generation.

The prototype (school-safety-page.jsx) hardcoded a verdict sentence per demo
school. This generates the same kind of sentence from the actual computed
fields (scoreable, transparency_grade, serious_per_1k vs. peers) so every
real school gets a truthful, template-driven verdict instead of invented
prose — the "why no score" copy below is reused near-verbatim from the
prototype since it was already carefully worded.
"""

WHY_NO_SCORE = (
    "We never grade a non-reporter as \"safe.\" When a school reports far less "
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


def build_verdict(scores: dict | None, district_avg: float | None, state_avg: float | None) -> str:
    if scores is None:
        return (
            "No incident data has been loaded for this school yet for any "
            "collection year."
        )

    if not scores.get("scoreable"):
        grade = scores.get("transparency_grade")
        expected = scores.get("expected_incidents")
        # Describe the RECORD, never the school. "This school is hiding
        # incidents" is a claim the data cannot support for any individual
        # school and a liability to publish; "schools this size normally
        # report N, this one reported almost none" is checkable. See
        # pipeline/peers.py on evidentiary framing.
        if grade in ("D", "E") and expected:
            return (
                f"Schools of this size and grade range typically report around "
                f"{round(expected):,} incidents; this one reported almost none. "
                "A record that thin can't support a safety score, so we don't "
                "publish one."
            )
        if grade == "C":
            return (
                "This school reported almost nothing. At its size a genuine zero "
                "is common enough that we won't call the record implausible — but "
                "it isn't evidence of safety either, so there's no score."
            )
        return "Reporting here is incomplete enough that we don't publish a score."

    rate = scores.get("serious_per_1k")
    grade = scores.get("transparency_grade")
    peer_rate = district_avg if district_avg is not None else state_avg
    peer_label = "district" if district_avg is not None else "state"

    if rate is None:
        return "Serious-incident data for this school is limited for this collection year."

    rel = _relative_word(rate, peer_rate)
    grade_clause = {
        "A": "and this school reported across every federal category — the numbers have something behind them.",
        "B": "and reporting is largely complete, with one or more categories missing.",
        "C": "though this school reported almost nothing, so the comparison says little either way.",
        "D": "though this school reported far less than others its size, so read the low count with caution.",
        "E": "though this school reported almost nothing while schools its size typically report many times more.",
    }.get(grade, "though reporting completeness for this school is limited.")

    return f"Serious incidents run {rel} the {peer_label} average, {grade_clause}"
