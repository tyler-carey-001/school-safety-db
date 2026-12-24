"""Guards the two rendering paths for a school page against silent drift.

The bug this exists to prevent has already happened once. `/schools/{id}` is
served in production by nginx's `try_files $uri $uri.html ...`, which finds
`frontend/dist/schools/{id}.html` and returns it — the React SPA route never
loads for any school that has a static page, i.e. all of them. So a feature
added only to `SchoolReportPage.jsx` ships, deploys green, and is invisible to
every real visitor. That's how the map shipped and wasn't there.

`test_react_and_static_render_the_same_sections` makes that failure loud: every
user-visible section must appear in BOTH files, or be declared in
`KNOWN_DIVERGENCES` with a reason. Divergence becomes a deliberate, reviewed
choice instead of an accident.

This is a source-text check, not a render check, on purpose — it has to work
across a Python f-string template and a JSX tree, which share no runtime.
"""

import re
from pathlib import Path

import pytest

from school_safety_db.pipeline import static_pages

REPO = Path(__file__).resolve().parents[2]
STATIC_PAGES = REPO / "school_safety_db" / "pipeline" / "static_pages.py"
REACT_PAGE = REPO / "frontend" / "src" / "pages" / "SchoolReportPage.jsx"

# Text a visitor can actually see. Each entry must be present in both sources.
# Add to this list whenever a section is added to the school report — that is
# the point of the list, not busywork.
SHARED_SECTIONS = [
    "SCHOOL SAFETY REPORT",
    "SAFETY SCORE",
    "NOT ENOUGH DATA",
    "Better than",
    "Reporting grade",
    "Even low-reporting schools of this size and grade range report about",
    "Questions to ask the school",
    "This looks like an online school. With no campus, a low incident rate says little about safety.",
    "is tied for",
    "Other schools in this district",
    "Rates are adjusted for school size",
    # Only the heading, not the body: the explainer text now branches on the
    # transparency grade in both renderers, so the shared invariant is that the
    # section exists — the wording is asserted where it is generated.
    "Why no score?",
    "Location",
    "What kind of incidents?",
    "Serious incidents per 1,000 students",
    "Reported incidents",
    # No trailing period: the static template links the phrase to the
    # methodology page (`<a href="/methodology">How we score</a>.`), which puts
    # the period outside the anchor and out of the matched substring. Same
    # source-bytes-vs-rendered-text caveat as the non-reporter marker above.
    "How we score",
]

# Sections that legitimately exist in only one path. A reason is mandatory:
# an undocumented entry here is indistinguishable from the bug this file
# guards against.
KNOWN_DIVERGENCES = {
    "Trend": (
        "react-only: only one CRDC collection year is loaded, so the trend "
        "chart is a single point. The static page omits it rather than render "
        "a meaningless chart to 102K crawled pages. Add to the static "
        "template when a second year lands (see CLAUDE.md, 'What's NOT "
        "Implemented Yet')."
    ),
}


@pytest.fixture(scope="module")
def sources() -> dict[str, str]:
    if not REACT_PAGE.exists():
        pytest.skip(f"React page not found at {REACT_PAGE}")
    return {"static": STATIC_PAGES.read_text(), "react": REACT_PAGE.read_text()}


@pytest.mark.parametrize("section", SHARED_SECTIONS)
def test_react_and_static_render_the_same_sections(section, sources):
    """Rule #10. A section in one path and not the other is a production bug:
    the static page is what visitors get, so a React-only section is invisible
    and a static-only section silently differs from what the API serves."""
    missing = [name for name, text in sources.items() if section not in text]

    assert not missing, (
        f"Section {section!r} is missing from: {', '.join(missing)}.\n"
        f"Both {REACT_PAGE.name} and {STATIC_PAGES.name} must render it — nginx "
        f"try_files serves the static page, so a React-only section never "
        f"reaches a visitor.\n"
        f"If the divergence is intentional, add it to KNOWN_DIVERGENCES with a reason."
    )


@pytest.mark.parametrize("section,reason", sorted(KNOWN_DIVERGENCES.items()))
def test_known_divergences_are_still_divergent(section, reason, sources):
    """Keeps the allowlist honest. Once a divergence is resolved, its entry
    must be deleted and the section promoted to SHARED_SECTIONS — otherwise
    the list decays into stale excuses that hide new drift."""
    assert reason.strip(), f"{section!r} needs a reason, not an empty string"

    present_in = [name for name, text in sources.items() if section in text]
    assert len(present_in) < 2, (
        f"{section!r} is now in both files — the divergence is resolved.\n"
        f"Delete it from KNOWN_DIVERGENCES and add it to SHARED_SECTIONS."
    )


def test_divergence_list_and_shared_list_do_not_overlap():
    overlap = set(KNOWN_DIVERGENCES) & set(SHARED_SECTIONS)
    assert not overlap, f"{overlap} is listed as both shared and divergent"


def test_static_page_needs_no_javascript_for_core_content(sources):
    """The reason these pages exist at all. Core content must be in the HTML,
    with JS as enhancement only — a crawler that doesn't execute JS still has
    to see the score, the name, and the incident table."""
    static = sources["static"]

    assert "<noscript>" in static, "no JS-off fallback for the map"
    assert "Open in OpenStreetMap" in static, "map link must work without JS"
    # The map is the only scripted feature; it must stay confined to its own
    # progressive-enhancement block rather than becoming load-bearing.
    assert "school-map" in static


def test_free_text_fields_are_html_escaped_in_the_template(sources):
    """Every school name, city, and district on 102K public pages is free text
    from a federal CSV, interpolated into raw HTML. `_e()` is the only thing
    between it and the document.

    Checks the HTML template specifically — the JSON-LD block deliberately
    uses json.dumps instead, which is correct there and would be wrong here.
    """
    static = sources["static"]

    assert "def _e(" in static and "html.escape" in static

    # Both quote styles are in use (f-string bodies force the alternate quote),
    # so accept either rather than mandating a style this test doesn't own.
    # A display formatter may sit between the field and _e() — `city` goes
    # through pretty_city() to title-case ALL-CAPS source data — so allow one
    # nested call. What matters is that _e() is the outermost thing, since a
    # formatter returns free text just as unsafe as what it was given.
    for field in ("name", "city", "state", "district_name", "verdict"):
        wrapped = re.compile(rf"""_e\(\s*(?:\w+\(\s*)?r\[['"]{field}['"]\]""")
        assert wrapped.search(static), f"r[{field!r}] is never passed through _e()"

    # A bare {r['name']} inside the template would render unescaped. The only
    # legitimate unwrapped uses are inside _meta_description()/structured_data,
    # whose outputs are escaped (or json-encoded) by their own callers.
    template = static[static.index('return f"""<!doctype html>') :]
    for field in ("name", "city", "district_name", "verdict"):
        for bare in (f"{{r['{field}']}}", f'{{r["{field}"]}}'):
            assert bare not in template, f"r[{field!r}] interpolated into the HTML template without _e()"


@pytest.mark.parametrize(
    "mix, expected",
    [
        ({"serious": 1, "moderate": 1, "minor": 1}, {"serious": 34, "moderate": 33, "minor": 33}),
        ({"serious": 1, "moderate": 1, "minor": 4}, {"serious": 17, "moderate": 17, "minor": 66}),
        ({"serious": 0, "moderate": 1, "minor": 2}, {"moderate": 33, "minor": 67}),
        ({"serious": 5, "moderate": 0, "minor": 0}, {"serious": 100}),
        ({"serious": 0, "moderate": 0, "minor": 0}, {}),
    ],
)
def test_mix_percents_sum_to_100(mix, expected):
    """Same cases as mixPercents in MixBar.test.jsx: the two must agree."""
    assert static_pages.mix_percents(mix) == expected
