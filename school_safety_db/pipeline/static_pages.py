"""Generate real, crawlable static HTML for every school page.

Why this exists: the frontend is a client-rendered React SPA. A crawler or
fetcher that doesn't execute JavaScript gets an empty `<div id="root"></div>`
shell — no school name, no score, no text at all. Since the whole SEO
strategy is ~100K individually indexable school pages, that's a real defect,
not a cosmetic one.

Rather than re-platforming onto a JS framework with SSR/SSG (Next.js, etc.),
this reuses the exact same data (`queries.get_school_report` — the same
function the JSON API calls) and renders it directly to a self-contained
HTML document per school: real <title>, meta description, Open Graph tags,
JSON-LD structured data, and the full visible content in plain HTML/CSS (no
JS required to read it). These are the CANONICAL pages served for
`/schools/{id}` in production — see deploy/school-safety-db.nginx.conf's
`try_files $uri $uri.html ...` — the React SPA route for the same path is
kept only as a fallback for any school not yet (re)generated.

Deliberately NOT using Jinja2 or any templating engine — one f-string
template, no new dependency, consistent with this project's "no new
dependency for one thing" pattern (see AffordableSafePage.jsx).
"""

import html
import json
import os
import re

# STATE_NAMES/state_name moved to school_safety_db.states so web/queries.py can
# use them for search without importing this module (which imports web.queries —
# that would cycle). Re-exported below because seo_pages imports them from here.
from school_safety_db.pipeline.crdc_process import MIN_ENROLLMENT
from school_safety_db.pipeline.indexing import ROBOTS_NOINDEX, is_indexable
from school_safety_db.states import STATE_NAMES, state_name  # noqa: F401
from school_safety_db.web import queries
from school_safety_db.web.narrative import NO_SCORE_NOT_UNSAFE

SITE_NAME = "School Safety Index"
BASE_URL = "https://schoolsafetyindex.com"

# Mirrors frontend/src/styles/tokens.js — kept in sync manually since this
# is a separate (non-JS) rendering path with no shared source of truth.
COLORS = {
    "paper": "#F1F4F2",
    "card": "#FFFFFF",
    "ink": "#1B2A2F",
    "mutedSolid": "#5F706C",
    "line": "#DDE5E1",
    "safe": "#157F63",
    "caution": "#8A5A00",
    "serious": "#A93A3A",
    "gray": "#6B7772",
}
MIX_COLOR = {"serious": COLORS["serious"], "moderate": COLORS["caution"], "minor": COLORS["safe"]}
# Below this many incidents the mix-bar percentages are mostly noise.
SMALL_N = 10
SEAL_CAPTION = (
    "rates how complete this school's federal incident report is. It is not a grade for safety or teaching."
)
PER_K_NOTE = (
    "Rates are adjusted for school size: a small school's rate is pulled toward the rate of "
    "similar-sized schools, so it can be above zero even when no serious incidents were reported. "
    "Averages cover scored schools only."
)
PER_K_NOTE_UNSCORED = (
    "This school's own rate is not shown because its record is too thin to compare. "
    "Averages cover scored schools only."
)
QUESTIONS_LEAD = (
    "This page shows only what the school reported to the federal government. "
    "The principal or district office can tell you more."
)
QUESTIONS = (
    "How are fights, threats and bullying recorded at this school?",
    "Where can I see this year's discipline numbers?",
)
CRDC_URL = "https://civilrightsdata.ed.gov/"
PEERS_NOTE = "The highest-scoring schools in the district are listed first."
INCIDENT_TABLE_NOTE = (
    "These are the counts the school reported to the federal government. "
    "A 0 means the school reported none. It does not confirm that none happened. "
    "\u201cNo figure\u201d means the federal data has no number for that category."
)
MIX_LABEL = {
    "serious": "Serious (violent or police-involved)",
    "moderate": "Moderate",
    "minor": "Minor / conduct",
}


def _ld_script(data: dict) -> str:
    """A JSON-LD <script> block.

    json.dumps (not repr/f-string interpolation) — repr() produces
    single-quoted Python literals, which is not valid JSON. The `</`
    replacement stops a value containing "</script>" from breaking out of the
    tag; json.dumps does not escape it.
    """
    # Built outside the f-string: a backslash inside an f-string expression
    # is a SyntaxError before Python 3.12, and requires-python is >=3.10.
    payload = json.dumps(data, indent=2).replace("</", "<\\/")
    return f'<script type="application/ld+json">\n{payload}\n</script>'


def breadcrumb_ld(items: list[tuple[str, str]]) -> dict:
    """schema.org BreadcrumbList from (name, url) pairs, in trail order.

    Shared by the school pages and the geo pages: both already render a
    breadcrumb line visually and neither annotated it, so the trail was
    invisible to search engines.
    """
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "item": url}
            for i, (name, url) in enumerate(items, 1)
        ],
    }


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def pretty_city(name: str) -> str:
    """Source data casing is often ALL CAPS ('RENO'); title-case those for
    display, leave mixed-case names ('McKees Rocks') alone."""
    if name and name.isupper():
        return name.title()
    return name or ""


def city_slug_map(conn) -> dict:
    """Deterministic {(state, UPPER(TRIM(city))): url_slug} for every city that
    has at least one school. Groups exactly like pipeline/rankings.py (state +
    upper-trimmed city — see docs/ARCHITECTURE.md on name collisions). Rare same-state
    slug collisions ("ST. LOUIS" vs "ST LOUIS") get -2/-3 suffixes in sorted
    order, so the mapping is stable across runs. Must be the single source of
    slugs for BOTH generating city pages and linking to them from school pages."""
    rows = conn.execute(
        """
        SELECT DISTINCT state, UPPER(TRIM(city)) AS city_key
        FROM schools
        WHERE city IS NOT NULL AND TRIM(city) != ''
        ORDER BY state, city_key
        """
    ).fetchall()
    mapping: dict = {}
    used: dict = {}
    for row in rows:
        st, key = row["state"], row["city_key"]
        base = slugify(key)
        if not base:
            continue
        n = used.get((st, base), 0)
        mapping[(st, key)] = base if n == 0 else f"{base}-{n + 1}"
        used[(st, base)] = n + 1
    return mapping


def pretty_district(name: str) -> str:
    """Same ALL-CAPS normalization as `pretty_city`.

    District names arrive as inconsistently cased as city names ("Madison City"
    next to "PUERTO RICO DEPARTMENT OF EDUCATION") and nothing was normalizing
    them, because until district pages existed they only ever appeared as
    plain text in a table cell.
    """
    if name and name.isupper():
        return name.title()
    return name or ""


def district_slug_map(conn) -> dict:
    """Deterministic {(state, nces_lea_id): url_slug} for every district with
    at least one school.

    Keyed on the LEA ID, not the name: unlike cities, districts have a real
    normalized identifier, so grouping is exact. The slug still comes from the
    name (a URL of /districts/nv/3200480 helps nobody), which reintroduces the
    collision problem — 57 same-state name groups covering 127 districts, e.g.
    Ohio's wall of "*-local" districts. Those get -2/-3 suffixes in sorted
    order so the mapping is stable across runs.

    Same contract as `city_slug_map`: this must be the single source of slugs
    for BOTH generating district pages and linking to them from school, city
    and state pages.
    """
    rows = conn.execute(
        """
        SELECT DISTINCT state, nces_lea_id,
               UPPER(TRIM(COALESCE(district_name, ''))) AS name_key
        FROM schools
        WHERE nces_lea_id IS NOT NULL AND TRIM(nces_lea_id) != ''
        ORDER BY state, name_key, nces_lea_id
        """
    ).fetchall()
    entries = [
        (r["state"], r["nces_lea_id"], slugify(r["name_key"]) or f"district-{r['nces_lea_id']}") for r in rows
    ]

    # Two passes, because districts are commonly named with a trailing number
    # ("Fremont Re-1", "Fremont Re-2"). A single pass that appends -2 to the
    # second "Fremont Re" would hand it the slug that genuinely belongs to
    # "Fremont Re-2". So every district whose base slug is unique claims it
    # first, and only then do contested ones take suffixes, skipping anything
    # already owned: a real name always beats a synthesized suffix.
    # Cities never hit this, which is why city_slug_map is a simple counter.
    seen: set = set()
    contested: set = set()
    for st, _lea, base in entries:
        if (st, base) in seen:
            contested.add((st, base))
        seen.add((st, base))

    mapping: dict = {}
    taken: set = set()
    for st, lea, base in entries:
        if (st, base) not in contested:
            mapping[(st, lea)] = base
            taken.add((st, base))

    for st, lea, base in entries:
        if (st, lea) in mapping:
            continue
        slug, n = base, 1
        while (st, slug) in taken:
            n += 1
            slug = f"{base}-{n}"
        mapping[(st, lea)] = slug
        taken.add((st, slug))
    return mapping


def city_url(state: str, slug: str) -> str:
    return f"/cities/{state.lower()}/{slug}"


def district_url(state: str, slug: str) -> str:
    return f"/districts/{state.lower()}/{slug}"


def state_url(state: str) -> str:
    return f"/states/{state.lower()}"


def score_chip(score, scoreable) -> str:
    """Small colored score badge used in school-list tables (peer section here,
    city/state pages in seo_pages.py)."""
    color = _score_color(score, scoreable)
    # "No score", not a dash: a dash reads as a loading error, is skipped by
    # screen readers and survives translation as a dash.
    label = str(round(score)) if (scoreable and score is not None) else "No score"
    size = "13px" if label != "No score" else "11.5px"
    return (
        f'<span style="display:inline-block;min-width:34px;text-align:center;font-weight:700;white-space:nowrap;'
        f'font-size:{size};color:#fff;background:{color};border-radius:6px;padding:3px 8px;">{label}</span>'
    )


def _score_color(score, scoreable):
    if not scoreable or score is None:
        return COLORS["gray"]
    if score >= 70:
        return COLORS["safe"]
    if score >= 45:
        return COLORS["caution"]
    return COLORS["serious"]


def _e(value) -> str:
    """HTML-escape any data-derived text before inserting into the template."""
    return html.escape(str(value)) if value is not None else ""


def _meta_description(r: dict) -> str:
    loc = f"{pretty_city(r['city'])}, {r['state']}" if r["city"] else r["state"]
    if r["scoreable"]:
        return (
            f"{r['name']} in {loc} has a safety score of {round(r['safety_score'])}/100 "
            f"and a {r['transparency_grade']} transparency grade, based on federal CRDC "
            f"incident data. See the full breakdown and how it compares to district and "
            f"state averages."
        )
    return (
        f"Safety data for {r['name']} in {loc}. See what's reported (and what isn't) "
        f"in federal CRDC incident data, and why we do or don't publish a score."
    )


def mix_percents(mix: dict) -> dict:
    """Whole-number percentage labels that always add up to 100.

    Plain rounding can give 99 or 101 (1/1/1 rounds to 33 three times), so the
    leftover points go to the largest fractional parts. Ties resolve in the
    fixed serious, moderate, minor order. Same rule as mixPercents in MixBar.jsx.
    """
    keys = [k for k in ("serious", "moderate", "minor") if mix[k]]
    total = sum(mix[k] for k in keys)
    if not total:
        return {}
    floors = {k: (100 * mix[k]) // total for k in keys}
    leftover = 100 - sum(floors.values())
    by_remainder = sorted(keys, key=lambda k: -((100 * mix[k]) % total))
    for k in by_remainder[:leftover]:
        floors[k] += 1
    return floors


def _mix_bar_html(mix: dict) -> str:
    total = mix["serious"] + mix["moderate"] + mix["minor"]
    if not total:
        return (
            f'<p style="color:{COLORS["mutedSolid"]};font-style:italic;">'
            "The school reported no incidents in any category.</p>"
        )
    segments = []
    legend = []
    percents = mix_percents(mix)
    for key in ("serious", "moderate", "minor"):
        n = mix[key]
        if not n:
            continue
        pct = percents[key]
        segments.append(
            f'<div style="width:{pct}%;background:{MIX_COLOR[key]};color:#fff;'
            f"display:flex;align-items:center;justify-content:center;font-size:12.5px;"
            f'font-weight:700;min-width:26px;">{pct}%</div>'
        )
        legend.append(
            f'<span style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;margin-right:18px;">'
            f'<span style="width:10px;height:10px;border-radius:2px;background:{MIX_COLOR[key]};'
            f'display:inline-block;"></span>{_e(MIX_LABEL[key])} · {n}</span>'
        )
    return (
        f'<div style="display:flex;height:34px;border-radius:6px;overflow:hidden;border:1px solid {COLORS["line"]};">'
        f"{''.join(segments)}</div>"
        f'<div style="margin-top:10px;">{"".join(legend)}</div>'
        f'<p style="font-size:12.5px;color:{COLORS["mutedSolid"]};margin:10px 0 0;">{_e(mix_note(total))}</p>'
    )


def mix_note(total: int) -> str:
    """Caption under the severity bar. Same wording as MixBar.jsx."""
    note = f"Share of the {total:,} incident{'' if total == 1 else 's'} this school reported."
    if total < SMALL_N:
        note += " With so few incidents, one more or one fewer changes these percentages a lot."
    return note


def _per_k_html(per_k: list) -> str:
    if not per_k:
        return ""
    max_val = max(p["value"] for p in per_k) or 1
    rows = []
    for p in per_k:
        width = round(100 * p["value"] / max_val)
        rows.append(
            f'<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;">'
            f'<div style="min-width:110px;font-size:12.5px;color:{COLORS["mutedSolid"]};">{_e(p["name"])}</div>'
            f'<div style="flex:1;background:#EEF1EF;border-radius:4px;overflow:hidden;">'
            f'<div style="width:{width}%;background:{COLORS["ink"]};height:18px;"></div></div>'
            f'<div style="min-width:50px;text-align:right;font-size:12.5px;font-weight:600;">{p["value"]}</div>'
            f"</div>"
        )
    return "".join(rows)


def _incident_table_html(rows: list) -> str:
    # A category with no count is shown, in grey, rather than dropped: the
    # verdict says "a few left blank", and a parent should be able to see
    # which. A blank is not a zero and must not look like one.
    if not any(r["count"] is not None for r in rows):
        return f'<p style="color:{COLORS["mutedSolid"]};font-style:italic;">No incident categories reported for this school year.</p>'
    trs = []
    for r in rows:
        tier_label = MIX_LABEL.get(r["tier"], "").split(" ")[0]
        if r["count"] is None:
            count_cell = (
                f'<td style="padding:8px 6px;text-align:right;color:{COLORS["mutedSolid"]};'
                f'font-style:italic;">no figure</td>'
            )
        else:
            count_cell = f'<td style="padding:8px 6px;text-align:right;font-weight:600;">{r["count"]:,}</td>'
        trs.append(
            f'<tr style="border-top:1px solid {COLORS["line"]};">'
            f'<th scope="row" style="padding:8px 6px;text-align:left;font-weight:400;">{_e(r["label"])}</th>'
            f"{count_cell}"
            f'<td style="padding:8px 6px;text-align:right;">'
            f'<span style="font-size:11px;font-weight:700;color:#fff;background:{MIX_COLOR.get(r["tier"], COLORS["gray"])};'
            f'border-radius:4px;padding:2px 7px;">{_e(tier_label)}</span></td></tr>'
        )
    return (
        f'<p style="font-size:12.5px;color:{COLORS["mutedSolid"]};margin:0 0 10px;">{INCIDENT_TABLE_NOTE}</p>'
        '<table style="width:100%;border-collapse:collapse;font-size:13.5px;">'
        f'<thead><tr style="text-align:left;color:{COLORS["mutedSolid"]};font-size:11.5px;letter-spacing:0.08em;">'
        '<th scope="col">TYPE OF INCIDENT</th><th scope="col" style="text-align:right;">REPORTED BY SCHOOL</th>'
        '<th scope="col" style="text-align:right;">SEVERITY</th></tr></thead>'
        f"<tbody>{''.join(trs)}</tbody></table>"
    )


def _peers_section_html(r: dict, city_slug: str | None) -> str:
    """Comparison table of other schools in the same district — the top thing
    a parent (or agent) does next after reading one school's report. Also the
    internal-link mesh that lets crawlers walk between the ~100K pages."""
    peers = r.get("peers") or []
    if not peers:
        return ""

    rank_line = ""
    dr = r.get("district_rank")
    if dr and dr["total"] > 1:
        ranks = "is tied for" if dr.get("tied") else "ranks"
        rank_line = (
            f'<p style="font-size:13.5px;margin:0 0 12px;color:{COLORS["mutedSolid"]};">'
            f'{_e(r["name"])} {ranks} <strong style="color:{COLORS["ink"]};">#{dr["rank"]} of '
            f"{dr['total']}</strong> schools with a score in this district. All grade levels are "
            f"ranked together, and schools with no score are not ranked.</p>"
        )

    trs = []
    for p in peers:
        grades = f"{_e(p['grade_low'])}–{_e(p['grade_high'])}" if p["grade_low"] and p["grade_high"] else ""
        trs.append(
            f'<tr style="border-top:1px solid {COLORS["line"]};">'
            f'<td style="padding:8px 6px;"><a href="/schools/{_e(p["nces_school_id"])}" '
            f'style="font-weight:600;text-decoration:none;">{_e(p["name"])}</a></td>'
            f'<td style="padding:8px 6px;color:{COLORS["mutedSolid"]};font-size:12.5px;">{grades}</td>'
            f'<td style="padding:8px 6px;text-align:right;">{score_chip(p["safety_score"], p["scoreable"])}</td>'
            f'<td style="padding:8px 6px;text-align:right;font-weight:600;">{_e(p["transparency_grade"] or "")}</td></tr>'
        )

    city_link = ""
    if city_slug and r["city"]:
        city_link = (
            f'<p style="margin:12px 0 0;font-size:13px;">'
            f'<a href="{city_url(r["state"], city_slug)}" style="font-weight:600;">'
            f"All schools in {_e(pretty_city(r['city']))}, {_e(r['state'])} →</a></p>"
        )

    return f"""
    <section style="background:{COLORS["card"]};border:1px solid {COLORS["line"]};border-radius:10px;padding:20px 22px;margin-bottom:14px;">
      <h2 style="font-family:'Zilla Slab',Georgia,serif;font-size:19px;font-weight:600;margin:0 0 10px;">Other schools in this district</h2>
      {rank_line}
      <p style="font-size:12.5px;margin:0 0 8px;color:{COLORS["mutedSolid"]};">{PEERS_NOTE}</p>
      <div style="overflow-x:auto;">
      <table style="width:100%;border-collapse:collapse;font-size:13.5px;">
        <thead><tr style="text-align:left;color:{COLORS["mutedSolid"]};font-size:11.5px;letter-spacing:0.08em;">
        <th scope="col">SCHOOL</th><th scope="col">GRADE LEVELS</th><th scope="col" style="text-align:right;">SAFETY SCORE</th><th scope="col" style="text-align:right;">REPORTING GRADE</th></tr></thead>
        <tbody>{"".join(trs)}</tbody>
      </table>
      </div>
      {city_link}
    </section>"""


# Shown on a name-matched virtual school that does have a score. The D/E caveat
# below covers the unscored ones. Same wording in SchoolReportPage.jsx.
VIRTUAL_SCORED_NOTE = (
    "This looks like an online school. With no campus, a low incident rate says little about safety."
)


def score_meaning(score: float) -> str:
    """One plain sentence under the big number. The score is a national
    percentile, and without this line "58" reads as a failing school grade.
    Same wording as scoreMeaning() in SchoolReportPage.jsx."""
    n = round(score)
    if n < 1:
        return "In the lowest 1% of scored U.S. schools on reported incidents. Higher is better."
    if n > 99:
        return "In the top 1% of scored U.S. schools on reported incidents. Higher is better."
    return f"Better than {n} of every 100 scored U.S. schools on reported incidents. Higher is better."


def no_score_detail(r: dict) -> str:
    """Body of the "Why no score?" box (plain text; caller escapes nothing
    because there is no data-derived text in it beyond rounded numbers)."""
    grade = r.get("transparency_grade")
    expected = r.get("expected_incidents")
    if grade in ("D", "E") and expected:
        # expected_incidents is the rate of a LOW-reporting peer (25th
        # percentile, pipeline/peers.py), so "typically" would overstate it.
        detail = (
            f"Even low-reporting schools of this size and grade range report about "
            f"{round(expected):,} incidents in a year. This school reported far fewer. "
            f"We cannot tell from the data whether that was a quiet year or an incomplete "
            f"report, so we give no score."
        )
    elif grade == "C":
        detail = (
            "This school reported almost no incidents. For a school this size that can be "
            "true. But it does not show that the school is safe, so we give no score."
        )
    elif grade in ("A", "B"):
        detail = (
            f"This school has fewer than {MIN_ENROLLMENT} students on record. With so few "
            f"students, one incident would change the rate too much to score fairly."
        )
    else:
        detail = "This school's record doesn't cover enough of the federal categories to support a score."
    return f"{detail} {NO_SCORE_NOT_UNSAFE} Many schools have no score for the same reason."


def render_school_page(r: dict, city_slug: str | None = None, district_slug: str | None = None) -> str:
    """r is the exact dict shape returned by queries.get_school_report().
    city_slug (from city_slug_map) enables the link to this school's city
    page; None (e.g. API-only callers, tests) simply omits it."""
    url = f"{BASE_URL}/schools/{r['nces_school_id']}"
    title = f"{r['name']} — Safety Score & Report | {SITE_NAME}"
    description = _meta_description(r)
    color = _score_color(r["safety_score"], r["scoreable"])
    loc_bits = []
    if r["district_name"]:
        # Was dead text on all ~102K school pages — the district is the entity
        # parents most often search by name, and every school has exactly one.
        if district_slug:
            loc_bits.append(
                f'<a href="{district_url(r["state"], district_slug)}">'
                f"{_e(pretty_district(r['district_name']))}</a>"
            )
        else:
            loc_bits.append(_e(pretty_district(r["district_name"])))
    if r["grade_low"] and r["grade_high"]:
        loc_bits.append(f"Grades {_e(r['grade_low'])}–{_e(r['grade_high'])}")
    if r["enrollment"]:
        loc_bits.append(f"{r['enrollment']:,} students")
    if r["city"]:
        loc_bits.append(f"{_e(pretty_city(r['city']))}, {_e(r['state'])}")
    subtitle = " · ".join(loc_bits)

    # These pages intentionally ship zero required JS (that's the whole
    # point — see module docstring) so the CORE content must never depend on
    # it. The map below is a pure progressive enhancement: real content
    # (the "View on map" link) works with JS off; a JS-capable browser
    # additionally gets an embedded Leaflet map. This is NOT the same
    # component as frontend/src/components/SchoolMap.jsx (that's React —
    # these pages are plain HTML, served directly by nginx before the SPA
    # ever loads, per try_files in the nginx conf) — it's vanilla Leaflet,
    # loaded from a CDN the same way Google Fonts already is on this page.
    map_link = ""
    map_head_assets = ""
    map_script = ""
    if r["latitude"] is not None and r["longitude"] is not None:
        lat, lon = r["latitude"], r["longitude"]
        map_link = (
            f'<a href="https://www.openstreetmap.org/?mlat={lat}&amp;mlon={lon}#map=15/{lat}/{lon}" '
            f'target="_blank" rel="noopener" style="font-size:12.5px;font-weight:600;">Open in OpenStreetMap →</a>'
        )
        # No SRI hash pinned here (unlike a normal library import, we can't
        # verify a hash we didn't compute ourselves against the exact CDN
        # file without risking a wrong hash silently blocking the resource
        # in every browser — worse than no SRI). unpkg is the same class of
        # third-party CDN this page already trusts for Google Fonts.
        map_head_assets = '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">'
        map_script = f"""
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
    <script>
      var m = L.map('school-map', {{scrollWheelZoom: false}}).setView([{lat}, {lon}], 14);
      L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
      }}).addTo(m);
      L.circleMarker([{lat}, {lon}], {{color:'#fff', weight:2, fillColor:'{color}', fillOpacity:0.9, radius:8}}).addTo(m);
    </script>"""

    location_section = ""
    if map_link:
        location_section = f"""
    <section style="background:{COLORS["card"]};border:1px solid {COLORS["line"]};border-radius:10px;padding:20px 22px;margin-bottom:14px;">
      <h2 style="font-family:'Zilla Slab',Georgia,serif;font-size:19px;font-weight:600;margin:0 0 12px;">Location</h2>
      <div id="school-map" style="height:260px;border-radius:8px;overflow:hidden;background:#EEF1EF;"></div>
      <p style="margin:10px 0 0;"><noscript>Enable JavaScript to see the embedded map. </noscript>{map_link}</p>
    </section>"""

    structured_data = {
        "@context": "https://schema.org",
        "@type": "School",
        "name": r["name"],
        "url": url,
    }
    if r["city"]:
        structured_data["address"] = {
            "@type": "PostalAddress",
            "addressLocality": r["city"],
            "addressRegion": r["state"],
            "addressCountry": "US",
        }
        if r.get("zip"):
            structured_data["address"]["postalCode"] = r["zip"]
    if r.get("enrollment"):
        structured_data["numberOfStudents"] = r["enrollment"]
    if r.get("latitude") is not None and r.get("longitude") is not None:
        structured_data["geo"] = {
            "@type": "GeoCoordinates",
            "latitude": r["latitude"],
            "longitude": r["longitude"],
        }

    # The breadcrumb trail already renders visually below; this annotates the
    # same path so it can appear in the SERP. Annotation only — no new UI.
    crumbs = [("Home", f"{BASE_URL}/"), (state_name(r["state"]), f"{BASE_URL}{state_url(r['state'])}")]
    if r["city"] and city_slug:
        crumbs.append((pretty_city(r["city"]), f"{BASE_URL}{city_url(r['state'], city_slug)}"))
    crumbs.append((r["name"], url))

    # json.dumps (not repr/f-string interpolation) — repr() produces
    # single-quoted Python literals, which is not valid JSON. The </
    # replacement guards against a school name that happens to contain
    # "</script>" breaking out of the tag (json.dumps doesn't escape it).
    json_ld = _ld_script(structured_data) + "\n" + _ld_script(breadcrumb_ld(crumbs))

    # A page for a school with no scores row has no incident table, no score
    # and no verdict — its only unique content is its title. Thousands of those
    # under one folder is the thin-content pattern Google scopes by directory,
    # so they drag down the good pages beside them. See pipeline/indexing.py.
    robots_meta = "" if is_indexable(r) else ROBOTS_NOINDEX + "\n"

    year = r["school_year"]
    # No scores row at all: nothing to chart or tabulate. One message (the
    # verdict) instead of three slightly different ones blaming the school.
    has_record = bool(r["transparency_grade"] or r["rows"])

    if r["scoreable"]:
        score_block = (
            f"<div style=\"font-family:'Zilla Slab',Georgia,serif;font-size:64px;font-weight:700;"
            f'line-height:1;color:{color};">{round(r["safety_score"])}</div>'
            f'<div style="font-size:11px;letter-spacing:0.12em;font-weight:700;color:{COLORS["mutedSolid"]};margin-top:4px;">'
            f"SAFETY SCORE</div>"
            f'<div style="font-size:12.5px;color:{COLORS["ink"]};margin-top:6px;max-width:190px;line-height:1.4;">'
            f"{_e(score_meaning(r['safety_score']))}</div>"
        )
    else:
        score_block = (
            f"<div style=\"font-family:'Zilla Slab',Georgia,serif;font-size:34px;font-weight:700;"
            f'line-height:1.1;color:{color};">No score</div>'
            f'<div style="font-size:11px;letter-spacing:0.12em;font-weight:700;color:{COLORS["mutedSolid"]};margin-top:4px;">'
            f"NOT ENOUGH DATA</div>"
        )

    grade_seal = ""
    seal_caption = ""
    if r["transparency_grade"]:
        seal_color = (
            COLORS["safe"]
            if (r["scoreable"] and r["transparency_grade"] == "A")
            else (COLORS["caution"] if r["scoreable"] else COLORS["gray"])
        )
        grade_seal = (
            f'<div role="img" aria-label="Reporting grade {_e(r["transparency_grade"])}" '
            f'style="width:92px;height:92px;border-radius:50%;border:3px double {seal_color};'
            f"color:{seal_color};display:flex;flex-direction:column;align-items:center;justify-content:center;"
            f'flex-shrink:0;">'
            f"<div style=\"font-family:'Zilla Slab',Georgia,serif;font-size:40px;font-weight:700;line-height:1;\">"
            f"{_e(r['transparency_grade'])}</div>"
            f'<div style="font-size:9.5px;letter-spacing:0.1em;font-weight:700;">REPORTING</div></div>'
        )
        seal_caption = (
            f'<p style="flex:1 1 100%;font-size:12.5px;color:{COLORS["mutedSolid"]};margin:0;'
            f'border-top:1px solid {COLORS["line"]};padding-top:12px;">'
            f'<strong style="color:{COLORS["ink"]};">Reporting grade {_e(r["transparency_grade"])}</strong> '
            f"(also called the transparency grade) {SEAL_CAPTION} "
            f'<a href="/methodology">How grades work</a></p>'
        )

    year_note = ""
    if year:
        year_note = (
            f'<p style="font-size:12.5px;color:{COLORS["mutedSolid"]};margin:8px 0 0;">'
            f"Based on the {_e(year)} school year, the latest federal data. "
            f"Nothing after that year is included.</p>"
        )

    virtual_note = ""
    if r["scoreable"] and "virtual_school" in (r.get("flags") or ""):
        virtual_note = (
            f'<div style="background:#EEF1EF;border:1px dashed {COLORS["gray"]};border-radius:10px;'
            f'padding:14px 18px;margin-bottom:14px;font-size:13.5px;">{VIRTUAL_SCORED_NOTE}</div>'
        )

    no_score_note = ""
    if not r["scoreable"] and has_record:
        detail = no_score_detail(r)
        # Fully-virtual schools have no campus, so a zero is genuine. NCES ships
        # no virtual flag we can load (school_type has only four values), so
        # this is a name match — but shipping a D/E on a cyber charter with no
        # caveat is how "site accuses online school of hiding assaults" happens.
        if "virtual_school" in (r.get("flags") or ""):
            detail += (
                " <em>This looks like a fully-virtual school. With no physical campus a "
                "zero-incident report is expected, and this flag is very likely a false "
                'positive — see <a href="/limitations">limitations</a>.</em>'
            )
        no_score_note = (
            f'<div style="background:#EEF1EF;border:1px dashed {COLORS["gray"]};border-radius:10px;'
            f'padding:14px 18px;margin-bottom:14px;font-size:13.5px;">'
            f"<strong>Why no score?</strong> {detail}</div>"
        )

    peers_section = _peers_section_html(r, city_slug)

    geo_links = []
    if city_slug and r["city"]:
        geo_links.append(
            f'<a href="{city_url(r["state"], city_slug)}">Schools in {_e(pretty_city(r["city"]))}, {_e(r["state"])}</a>'
        )
    geo_links.append(
        f'<a href="{state_url(r["state"])}">{_e(state_name(r["state"]))} school safety rankings</a>'
    )
    geo_links.append('<a href="/methodology">How scores work</a>')
    breadcrumb_line = (
        f'<div class="no-print" style="font-size:13px;margin-bottom:18px;color:{COLORS["mutedSolid"]};">'
        + " · ".join(geo_links)
        + "</div>"
    )

    card = (
        f'style="background:{COLORS["card"]};border:1px solid {COLORS["line"]};'
        f'border-radius:10px;padding:20px 22px;margin-bottom:14px;"'
    )
    h2 = "style=\"font-family:'Zilla Slab',Georgia,serif;font-size:19px;font-weight:600;margin:0 0 12px;\""
    small = f'style="font-size:12.5px;color:{COLORS["mutedSolid"]};margin:10px 0 0;"'

    # An unscored school gets no bar of its own: a "0.8 vs district 8.9" bar
    # is exactly the comparison the withheld score refuses to make.
    per_k = r["perK"] if r["scoreable"] else [p for p in r["perK"] if p["name"] != "This school"]
    per_k_section = ""
    if per_k and has_record:
        if r["scoreable"]:
            n_serious = r["mix"]["serious"]
            counted = (
                f" This school reported {n_serious:,} serious incident{'' if n_serious == 1 else 's'}"
                + (f" among {r['enrollment']:,} students." if r["enrollment"] else ".")
            )
            per_k_note = PER_K_NOTE + counted
        else:
            per_k_note = PER_K_NOTE_UNSCORED
        per_k_section = f"""
      <section {card}>
        <h2 {h2}>Serious incidents per 1,000 students</h2>
        {_per_k_html(per_k)}
        <p {small}>{_e(per_k_note)}</p>
      </section>"""

    mix_section = table_section = ""
    if has_record:
        mix_section = f"""
    <section {card}>
      <h2 {h2}>What kind of incidents?</h2>
      {_mix_bar_html(r["mix"])}
    </section>"""
        table_section = f"""
    <section {card}>
      <h2 {h2}>Reported incidents</h2>
      {_incident_table_html(r["rows"])}
    </section>"""

    asked_year = f" for {_e(year)}" if year else ""
    questions_section = f"""
    <section {card}>
      <h2 {h2}>Questions to ask the school</h2>
      <p style="font-size:13.5px;margin:0 0 8px;">{QUESTIONS_LEAD}</p>
      <ul style="font-size:13.5px;margin:0 0 10px;padding-left:20px;line-height:1.6;">
        <li>What did this school report to the federal Civil Rights Data Collection{asked_year}?</li>
        <li>{QUESTIONS[0]}</li>
        <li>{QUESTIONS[1]}</li>
      </ul>
      <p style="font-size:13px;margin:0;"><a href="{CRDC_URL}" rel="noopener" style="font-weight:600;">Look up the federal record at civilrightsdata.ed.gov</a></p>
    </section>"""

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{_e(title)}</title>
<meta name="description" content="{_e(description)}">
<link rel="canonical" href="{url}">
{robots_meta}<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{_e(title)}">
<meta property="og:description" content="{_e(description)}">
<meta property="og:url" content="{url}">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{_e(title)}">
<meta name="twitter:description" content="{_e(description)}">
{json_ld}
{map_head_assets}
<style>
  @import url('https://fonts.googleapis.com/css2?family=Zilla+Slab:wght@500;600;700&family=Public+Sans:wght@400;600;700&display=swap');
  body {{ margin:0; background:{COLORS["paper"]}; font-family:'Public Sans',-apple-system,'Segoe UI',sans-serif; color:{COLORS["ink"]}; }}
  a {{ color:{COLORS["ink"]}; }}
  nav a {{ text-decoration:none; font-size:13.5px; font-weight:600; margin:0 10px; display:inline-block; white-space:nowrap; line-height:1.9; }}
  :focus-visible {{ outline:3px solid {COLORS["ink"]}; outline-offset:2px; }}
  .skip {{ position:absolute; left:-9999px; }}
  .skip:focus {{ left:8px; top:8px; background:{COLORS["card"]}; padding:8px 12px; z-index:1000; }}
  /* Agents print these to hand to clients — strip chrome, keep the report. */
  @media print {{
    nav, .no-print, #school-map {{ display:none !important; }}
    body {{ background:#fff; }}
  }}
</style>
</head>
<body>
<a class="skip" href="#main">Skip to main content</a>
<nav aria-label="Main" style="border-bottom:1px solid {COLORS["line"]};background:{COLORS["card"]};padding:14px 16px;text-align:center;">
  <a href="/">Search</a><a href="/rankings">Rankings</a><a href="/guide/affordable-safe-schools">Affordable &amp; Safe Guide</a><a href="/methodology">How It Works</a>
</nav>
<div style="max-width:780px;margin:0 auto;padding:26px 16px 60px;">
  <a href="/" class="no-print" style="font-size:13px;color:{COLORS["mutedSolid"]};text-decoration:none;">← Back to search</a>
  <main id="main" style="margin-top:12px;">
    <div style="font-size:11.5px;letter-spacing:0.16em;font-weight:700;color:{COLORS["mutedSolid"]};margin-bottom:18px;">
      SCHOOL SAFETY REPORT · {_e(r["school_year"] or "no data yet")}
    </div>
    <h1 style="font-family:'Zilla Slab',Georgia,serif;font-size:34px;font-weight:700;margin:0 0 4px;line-height:1.15;">{_e(r["name"])}</h1>
    <div style="font-size:14px;color:{COLORS["mutedSolid"]};margin-bottom:18px;">{subtitle}</div>

    <section style="background:{COLORS["card"]};border-radius:10px;margin-bottom:14px;border:1px solid {COLORS["line"]};
                     border-top:5px solid {color};padding:22px 22px 20px;display:flex;gap:22px;align-items:center;flex-wrap:wrap;">
      <div style="flex-shrink:0;">{score_block}</div>
      {grade_seal}
      <div style="flex:1 1 260px;">
        <p style="font-size:14.5px;line-height:1.55;margin:0;">{_e(r["verdict"])}</p>
        {year_note}
      </div>
      {seal_caption}
    </section>

    {virtual_note}
    {no_score_note}

    {location_section}
    {mix_section}
    {per_k_section}
    {table_section}
    {questions_section}
    {peers_section}
    {breadcrumb_line}

    <footer style="font-size:12.5px;color:{COLORS["mutedSolid"]};line-height:1.6;padding:6px 4px;">
      <strong style="color:{COLORS["ink"]};"><a href="/methodology">How we score</a> ·
      <a href="/limitations">Limitations</a>.</strong> Scores weight serious, hard-to-hide incidents
      (weapons, assaults, arrests, law-enforcement referrals) most heavily, normalize per 1,000 students, and shrink
      small-school rates toward the rate of similar-sized schools. The reporting (transparency) grade is separate: it measures
      whether a school's own reporting supports any claim about its safety, judged against ~1,500 schools of the
      same size and grade range nationally. We publish no score at all for a record that doesn't. Sources: U.S. Dept.
      of Education Civil Rights Data Collection (2021-22), NCES Common Core of Data. Data reflects what schools
      reported and may undercount actual incidents.
    </footer>
  </main>
</div>
{map_script}
</body>
</html>
"""


def generate_all_school_pages(conn, out_dir: str, progress_every: int = 10_000) -> dict:
    """Render one static page per school.

    Uses `queries.ReportCache` rather than calling `get_school_report` per
    school: the per-school path costs 7 queries each (~714K total, including
    204K full aggregate scans for district and state averages that have only
    17,624 and 52 distinct values). The cache loads each table once and serves
    identical reports from memory — see the ReportCache docstring, and
    tests/unit/test_queries_cache.py for the equivalence check that makes the
    substitution safe.
    """
    os.makedirs(out_dir, exist_ok=True)

    cache = queries.ReportCache(conn)
    ids = cache.school_ids()
    slugs = city_slug_map(conn)
    dslugs = district_slug_map(conn)
    lea_by_school = {r[0]: r[1] for r in conn.execute("SELECT nces_school_id, nces_lea_id FROM schools")}

    written = 0
    for i, nces_id in enumerate(ids, 1):
        report = cache.report(nces_id)
        if report is None:
            continue
        city_key = (report["city"] or "").strip().upper()
        city_slug = slugs.get((report["state"], city_key)) if city_key else None
        lea = lea_by_school.get(nces_id)
        district_slug = dslugs.get((report["state"], lea)) if lea else None
        with open(os.path.join(out_dir, f"{nces_id}.html"), "w", encoding="utf-8") as f:
            f.write(render_school_page(report, city_slug=city_slug, district_slug=district_slug))
        written += 1
        if progress_every and i % progress_every == 0:
            print(f"  {i:,}/{len(ids):,} pages…")

    return {"total_schools": len(ids), "pages_written": written}
