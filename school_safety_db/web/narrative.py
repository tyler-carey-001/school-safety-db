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
        flags = (scores.get("flags") or "").split(",")
        if "insufficient_data" in flags:
            return (
                "This school's reported data doesn't hold up against similar "
                "schools nearby — either very little was reported, or too few "
                "categories came through to trust the pattern. That points to "
                "non-reporting, not safety, so we don't publish a score."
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
        "A": "and this school reports across every data category — a strong sign the numbers reflect reality.",
        "B": "reporting is mostly complete — one data category was skipped.",
        "C": "reporting is partial, so treat this comparison as directional.",
    }.get(grade, "reporting completeness for this school is limited.")

    return f"Serious incidents run {rel} the {peer_label} average, {grade_clause}"
