"""Static city / state / methodology pages + sitemap + robots.txt.

Why this exists: the individual school pages (static_pages.py) answer "how
safe is THIS school?" — but parents deciding where to live, and real-estate
agents advising them, ask geo-first questions: "how are the schools in this
city?", "which nearby city has safer schools for the money?". These pages
answer that directly, reusing geo_rankings (already computed by
`compute-rankings`, including the Zillow ZHVI home-value cross-reference)
and the same visual language as the school pages.

They are also the crawl skeleton: before this module existed there was no
sitemap, no robots.txt, and no links INTO the ~102K school pages — each was
an orphan only discoverable through the JS-only SPA. Now:
  sitemap.xml -> /states -> /states/{st} -> /cities/{st}/{slug} -> /schools/{id}
with every hop plain HTML.

Same rendering philosophy as static_pages.py: one f-string template per page
type, zero required JS, no new dependencies. Trust rules from CLAUDE.md / docs/ARCHITECTURE.md
apply: always show denominators, warn on low samples, never rank a geo below
the `rankable` gate.
"""

import os
from datetime import date

from school_safety_db.pipeline.indexing import indexable_school_ids, state_page_keys
from school_safety_db.pipeline.static_pages import (
    BASE_URL,
    COLORS,
    SITE_NAME,
    _e,
    _ld_script,
    breadcrumb_ld,
    city_slug_map,
    city_url,
    district_slug_map,
    district_url,
    pretty_city,
    pretty_district,
    score_chip,
    state_name,
    state_url,
)

# Last time the hand-written page copy (/methodology, /limitations, the
# homepage intro) actually changed. Bump this when you edit that copy — it is
# the `lastmod` those pages advertise. Deliberately manual: a date derived from
# the deploy would re-date unchanged content on every run.
STATIC_CONTENT_CHANGED = "2026-12-23"

SHARD_SIZE = 40_000  # sitemap protocol caps a file at 50K URLs; stay under


# ---------------------------------------------------------------- chrome ----


def _page(title: str, description: str, path: str, body: str, extra_head: str = "") -> str:
    url = f"{BASE_URL}{path}"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{_e(title)}</title>
<meta name="description" content="{_e(description)}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{_e(title)}">
<meta property="og:description" content="{_e(description)}">
<meta property="og:url" content="{url}">
<meta name="twitter:card" content="summary">
{extra_head}
<style>
  @import url('https://fonts.googleapis.com/css2?family=Zilla+Slab:wght@500;600;700&family=Public+Sans:wght@400;600;700&display=swap');
  body {{ margin:0; background:{COLORS["paper"]}; font-family:'Public Sans',-apple-system,'Segoe UI',sans-serif; color:{COLORS["ink"]}; }}
  a {{ color:{COLORS["ink"]}; }}
  nav a {{ text-decoration:none; font-size:13.5px; font-weight:600; margin:0 10px; display:inline-block; white-space:nowrap; line-height:1.9; }}
  h1 {{ font-family:'Zilla Slab',Georgia,serif; font-size:32px; font-weight:700; margin:0 0 6px; line-height:1.15; }}
  h2 {{ font-family:'Zilla Slab',Georgia,serif; font-size:20px; font-weight:600; margin:0 0 12px; }}
  section {{ background:{COLORS["card"]}; border:1px solid {COLORS["line"]}; border-radius:10px; padding:20px 22px; margin-bottom:14px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th {{ text-align:left; color:{COLORS["mutedSolid"]}; font-size:11.5px; letter-spacing:0.08em; padding:0 6px 6px; }}
  td {{ padding:8px 6px; border-top:1px solid {COLORS["line"]}; }}
  .crumbs {{ font-size:13px; color:{COLORS["mutedSolid"]}; margin-bottom:14px; }}
  .crumbs a {{ color:{COLORS["mutedSolid"]}; }}
  .chips {{ display:flex; gap:10px; flex-wrap:wrap; margin:14px 0 18px; }}
  .chip {{ background:{COLORS["card"]}; border:1px solid {COLORS["line"]}; border-radius:8px; padding:10px 14px; }}
  .chip b {{ display:block; font-family:'Zilla Slab',Georgia,serif; font-size:22px; font-weight:700; line-height:1.1; }}
  .chip span {{ font-size:11px; letter-spacing:0.1em; font-weight:700; color:{COLORS["mutedSolid"]}; }}
  .note {{ background:#EEF1EF; border:1px dashed {COLORS["gray"]}; border-radius:10px; padding:14px 18px; margin-bottom:14px; font-size:13.5px; }}
  .skip {{ position:absolute; left:-9999px; top:0; background:#fff; color:#1B2A2F; padding:8px 12px; font-size:14px; font-weight:600; z-index:10; }}
  .skip:focus {{ left:8px; top:8px; }}
  :focus-visible {{ outline:3px solid #1B2A2F; outline-offset:2px; }}
  @media (max-width:560px) {{ .hide-sm {{ display:none; }} table {{ font-size:12.5px; }} th {{ font-size:10px; letter-spacing:0.03em; padding:0 3px 6px; }} td {{ padding:8px 3px; }} }}
  @media print {{ nav, .skip {{ display:none; }} body {{ background:#fff; }} }}
</style>
</head>
<body>
<a class="skip" href="#main">Skip to main content</a>
<nav aria-label="Main" style="border-bottom:1px solid {COLORS["line"]};background:{COLORS["card"]};padding:14px 16px;text-align:center;">
  <a href="/">Search</a><a href="/rankings">Rankings</a><a href="/guide/affordable-safe-schools">Affordable &amp; Safe Guide</a><a href="/methodology">How It Works</a>
</nav>
<div style="max-width:860px;margin:0 auto;padding:26px 16px 60px;">
<main id="main">
{body}
</main>
  <footer style="font-size:12.5px;color:{COLORS["mutedSolid"]};line-height:1.6;padding:6px 4px;">
    <strong style="color:{COLORS["ink"]};"><a href="/methodology">How we score</a> ·
    <a href="/limitations">Limitations</a>.</strong> Scores weight serious, hard-to-hide incidents most heavily,
    normalize per 1,000 students, and publish no score at all for a school whose own reporting doesn't support
    one. Sources: U.S. Dept. of Education Civil Rights Data Collection, NCES Common Core of Data, Zillow Home
    Value Index. Data reflects what schools reported and may undercount actual incidents. Not a prediction of
    future safety — pair it with your own visits and judgment.
  </footer>
</div>
</body>
</html>
"""


def _money(v) -> str:
    return f"${v:,.0f}" if v is not None else "—"


def _rate(v) -> str:
    """Average serious-incident rate for a ranking row. Shown next to the
    percentile because rounded percentiles repeat (the top 25 cities nearly
    all read 99 or 100) while the rates behind them differ."""
    return f"{v:,.2f}" if v is not None else "—"


# One-line key printed under every school table. The 70 / 45 cut points are the
# score_chip color bands in static_pages._score_color, not new thresholds.
_SCHOOL_TABLE_KEY = (
    "Score: 70 and up means fewer reported serious incidents than most scored U.S. schools; "
    "under 45 means more. No score means not enough data. Reporting grade rates how complete "
    "the school's federal report is, not how safe the school is."
)


def _school_table(rows: list, show_district: bool = False) -> str:
    """Shared school-list table. rows need: nces_school_id, name, grade_low,
    grade_high, enrollment, safety_score, transparency_grade, scoreable
    (+ district_name when show_district)."""
    trs = []
    for s in rows:
        grades = f"{_e(s['grade_low'])}–{_e(s['grade_high'])}" if s["grade_low"] and s["grade_high"] else ""
        district_td = (
            f'<td class="hide-sm" style="color:{COLORS["mutedSolid"]};font-size:12.5px;">{_e(s["district_name"] or "")}</td>'
            if show_district
            else ""
        )
        enroll = f"{s['enrollment']:,}" if s["enrollment"] else ""
        score_cell = score_chip(s["safety_score"], s["scoreable"])
        if not s["scoreable"] or s["safety_score"] is None:
            score_cell += (
                f' <span style="font-size:11px;color:{COLORS["mutedSolid"]};">insufficient data</span>'
            )
        trs.append(
            f'<tr><td><a href="/schools/{_e(s["nces_school_id"])}" style="font-weight:600;text-decoration:none;">{_e(s["name"])}</a></td>'
            f"{district_td}"
            f'<td style="color:{COLORS["mutedSolid"]};font-size:12.5px;">{grades}</td>'
            f'<td class="hide-sm" style="text-align:right;color:{COLORS["mutedSolid"]};font-size:12.5px;">{enroll}</td>'
            f'<td style="text-align:right;white-space:nowrap;">{score_cell}</td>'
            f'<td style="text-align:right;font-weight:600;">{_e(s["transparency_grade"] or "")}</td></tr>'
        )
    district_th = '<th scope="col" class="hide-sm">DISTRICT</th>' if show_district else ""
    return (
        f'<div style="overflow-x:auto;"><table><thead><tr><th scope="col">SCHOOL</th>{district_th}<th scope="col">GRADE LEVELS</th>'
        '<th scope="col" class="hide-sm" style="text-align:right;">STUDENTS</th>'
        '<th scope="col" style="text-align:right;">SCORE (0-100)</th>'
        '<th scope="col" style="text-align:right;">REPORTING GRADE</th></tr></thead>'
        f"<tbody>{''.join(trs)}</tbody></table></div>"
        f'<p style="font-size:12.5px;line-height:1.5;color:{COLORS["mutedSolid"]};margin:10px 0 0;">{_SCHOOL_TABLE_KEY}</p>'
    )


# -------------------------------------------------------- district pages ----


def render_district_page(
    state: str,
    lea_id: str,
    display: str,
    geo: dict | None,
    schools: list,
    cities: list,
    year: str,
) -> str:
    """One page per school district.

    The tier that was missing entirely: district names appeared as dead text on
    state, city and school pages, so ~102K school pages dead-ended on the one
    entity a parent most often searches for by name ("Washoe County schools").

    Only ~2,400 of 18,539 districts clear the `rankable` gate under METHOD
    1.0.0, so most of these pages have no percentile. They lead with a
    reporting profile instead of a hole — which is both a better page and the
    site's own thesis stated per-district, and it makes each one unique rather
    than 16,000 near-identical stubs.
    """
    st_full = state_name(state)
    n_schools = len(schools)
    n_scoreable = sum(1 for s in schools if s["scoreable"])
    n_silent = sum(1 for s in schools if (s["flags"] or "").find("silent_record") >= 0)

    chips = [
        f'<div class="chip"><b>{n_schools}</b><span>SCHOOLS</span></div>',
        f'<div class="chip"><b>{n_scoreable}</b><span>WITH A SCORE</span></div>',
    ]
    rank_note = ""
    desc_extra = ""
    if geo and geo["rankable"]:
        pct = round(geo["percentile_rank"])
        chips.append(
            f'<div class="chip"><b>{pct}</b><span>DISTRICT SAFETY PERCENTILE</span>'
            f'<small style="display:block;font-size:12px;color:{COLORS["mutedSolid"]};margin-top:3px;">'
            f"Higher than {pct}% of the U.S. districts we ranked</small></div>"
        )
        desc_extra = (
            f" {display} has a lower reported serious-incident rate than {pct}% of ranked U.S. districts."
        )
    else:
        # Lead with what IS known. A district where most schools reported
        # nothing is a finding, not a missing value.
        if n_silent:
            lead = (
                f"{n_silent} of its {n_schools} schools reported so little that we don't "
                f"publish a safety score for them"
            )
        else:
            lead = f"only {n_scoreable} of its {n_schools} schools have data we can score"
        rank_note = (
            f'<div class="note"><strong>Why no district ranking?</strong> {_e(display)} is not '
            f"ranked because {lead}. We rank a district only when at least 5 of its schools have "
            f"reporting complete enough to score, so a couple of schools can't stand in for a district-wide "
            f"pattern. Each school below still has its own full report, and the "
            f'<a href="/methodology">transparency grade</a> column shows how complete each record is.</div>'
        )
        desc_extra = f" {n_scoreable} of {n_schools} schools have data complete enough to score."

    city_links = ""
    if cities:
        links = " · ".join(
            f'<a href="{city_url(state, slug)}">{_e(pretty_city(name))}</a>' for name, slug in cities[:40]
        )
        city_links = (
            f"<section><h2>Cities in this district</h2>"
            f'<p style="font-size:14px;line-height:1.9;margin:0;">{links}</p></section>'
        )

    title = f"{display} — School Safety Scores & Report Cards | {SITE_NAME}"
    description = (
        f"School safety in {display}, {st_full}: federal incident-data safety scores and "
        f"transparency grades for {n_schools} schools.{desc_extra}"
    )
    path = district_url(state, _district_slug_for(state, lea_id))

    body = f"""
  <div class="crumbs"><a href="/states">All states</a> › <a href="{state_url(state)}">{_e(st_full)}</a> › {_e(display)}</div>
  <h1>{_e(display)}</h1>
  <p style="font-size:14px;color:{COLORS["mutedSolid"]};margin:0;">School district in {_e(st_full)} ·
  Safety scores and transparency grades from federal incident data · {_e(year)} collection</p>
  <div class="chips">{"".join(chips)}</div>
  {rank_note}
  <section>
    <h2>All {n_schools} schools, highest score first</h2>
    {_school_table(schools)}
  </section>
  {city_links}
"""
    extra_head = (
        _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "EducationalOrganization",
                "name": display,
                "url": f"{BASE_URL}{path}",
                "address": {
                    "@type": "PostalAddress",
                    "addressRegion": state,
                    "addressCountry": "US",
                },
            }
        )
        + "\n"
        + _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "name": f"Schools in {display}",
                "numberOfItems": n_schools,
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": i,
                        "name": s["name"],
                        "url": f"{BASE_URL}/schools/{s['nces_school_id']}",
                    }
                    for i, s in enumerate(schools[:50], 1)
                ],
            }
        )
        + "\n"
        + _ld_script(
            breadcrumb_ld(
                [
                    ("Home", f"{BASE_URL}/"),
                    (st_full, f"{BASE_URL}{state_url(state)}"),
                    (display, f"{BASE_URL}{path}"),
                ]
            )
        )
    )
    return _page(title, description, path, body, extra_head=extra_head)


# ------------------------------------------------------------ city pages ----


def render_city_page(
    state: str, city_key: str, display: str, geo: dict | None, schools: list, year: str
) -> str:
    st_full = state_name(state)
    loc = f"{display}, {state}"
    n_schools = len(schools)
    n_scoreable = sum(1 for s in schools if s["scoreable"])

    chips = [
        f'<div class="chip"><b>{n_schools}</b><span>SCHOOLS</span></div>',
        f'<div class="chip"><b>{n_scoreable}</b><span>WITH A SCORE</span></div>',
    ]
    rank_note = ""
    desc_extra = ""
    if geo and geo["rankable"]:
        pct = round(geo["percentile_rank"])
        chips.append(
            f'<div class="chip"><b>{pct}</b><span>CITY SAFETY PERCENTILE</span>'
            f'<small style="display:block;font-size:12px;color:{COLORS["mutedSolid"]};margin-top:3px;">'
            f"Higher than {pct}% of the U.S. cities we ranked</small></div>"
        )
        desc_extra = (
            f" {display} has a lower reported serious-incident rate than {pct}% of ranked U.S. cities."
        )
    else:
        rank_note = (
            f'<div class="note"><strong>Why no city ranking?</strong> Only {n_scoreable} of '
            f"{n_schools} schools here have reporting complete enough to score — we rank a city only when at "
            f"least 5 do, so one school's numbers can't masquerade as a citywide pattern. "
            f"Each school below still has its own full report.</div>"
        )
    if geo and geo["zhvi_latest"] is not None:
        chips.append(
            f'<div class="chip"><b>{_money(geo["zhvi_latest"])}</b><span>TYPICAL HOME VALUE</span></div>'
        )
        if geo["affordability_percentile"] is not None:
            chips.append(
                f'<div class="chip"><b>{round(geo["affordability_percentile"])}%</b><span>OF CITIES COST MORE</span></div>'
            )
        desc_extra += f" Typical home value {_money(geo['zhvi_latest'])} (Zillow ZHVI)."

    title = f"Schools in {loc} — Safety Scores & Report Cards | {SITE_NAME}"
    description = (
        f"School safety in {display}, {st_full}: federal incident-data safety scores and "
        f"transparency grades for {n_schools} schools.{desc_extra}"
    )

    zhvi_line = ""
    if geo and geo["zhvi_latest"] is not None:
        zhvi_line = (
            f'<p style="font-size:13.5px;color:{COLORS["mutedSolid"]};margin:0 0 16px;">'
            f'Typical home value: <strong style="color:{COLORS["ink"]};">{_money(geo["zhvi_latest"])}</strong>'
            f" (Zillow ZHVI, {_e(geo['zhvi_month'] or 'latest')})"
            + (
                f" — cheaper than {round(geo['affordability_percentile'])}% of ZHVI-matched cities."
                if geo["affordability_percentile"] is not None
                else "."
            )
            + ' Comparing safety against price? See the <a href="/guide/affordable-safe-schools">Affordable &amp; Safe guide</a>.</p>'
        )

    body = f"""
  <div class="crumbs"><a href="/states">All states</a> › <a href="{state_url(state)}">{_e(st_full)}</a> › {_e(display)}</div>
  <h1>Schools in {_e(display)}, {_e(state)}</h1>
  <p style="font-size:14px;color:{COLORS["mutedSolid"]};margin:0;">Safety scores and transparency grades from federal
  incident data · {_e(year)} collection</p>
  <div class="chips">{"".join(chips)}</div>
  {rank_note}
  {zhvi_line}
  <section>
    <h2>All schools, highest score first</h2>
    {_school_table(schools, show_district=True)}
  </section>
"""
    # City and state pages carried no structured data at all despite rendering
    # a breadcrumb trail and a ranked table — both are annotatable as-is.
    path = city_url(state, _slug_for(state, city_key))
    extra_head = (
        _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "Place",
                "name": f"{display}, {state}",
                "url": f"{BASE_URL}{path}",
                "address": {
                    "@type": "PostalAddress",
                    "addressLocality": display,
                    "addressRegion": state,
                    "addressCountry": "US",
                },
            }
        )
        + "\n"
        + _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "ItemList",
                "name": f"Schools in {display}, {state}",
                "numberOfItems": len(schools),
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": i,
                        "name": s["name"],
                        "url": f"{BASE_URL}/schools/{s['nces_school_id']}",
                    }
                    for i, s in enumerate(schools[:50], 1)
                ],
            }
        )
        + "\n"
        + _ld_script(
            breadcrumb_ld(
                [
                    ("Home", f"{BASE_URL}/"),
                    (state_name(state), f"{BASE_URL}{state_url(state)}"),
                    (f"{display}, {state}", f"{BASE_URL}{path}"),
                ]
            )
        )
    )
    return _page(title, description, path, body, extra_head=extra_head)


# _slug_for is set per-run by generate_geo_pages (the slug map is computed
# once and shared with the school-page generator) — module-level so
# render_city_page doesn't need it threaded through every call.
_SLUGS: dict = {}


def _slug_for(state: str, city_key: str) -> str:
    return _SLUGS.get((state, city_key), "")


_DISTRICT_SLUGS: dict = {}


def _district_slug_for(state: str, lea_id: str) -> str:
    return _DISTRICT_SLUGS.get((state, lea_id), "")


# ----------------------------------------------------------- state pages ----


def render_state_page(
    state: str,
    geo: dict | None,
    cities: list,
    districts: list,
    all_cities: list,
    all_districts: list,
    year: str,
    editorial: str = "",
    total_schools: int | None = None,
) -> str:
    st_full = state_name(state)
    # `geo_rankings.n_schools` counts schools with a SCORES ROW (Nevada: 732),
    # not every public school in the state (769). A chip labelled "SCHOOLS"
    # has to mean all of them, or it contradicts the editorial prose on the
    # same page — which it did on 52 of 57 states until this was passed in.
    # Same root confusion as the Clark County scored-set error.
    n_schools = (
        total_schools
        if total_schools is not None
        else (geo["n_schools"] if geo else sum(c["n_schools"] for c in cities))
    )
    n_scoreable = geo["n_scoreable"] if geo else 0

    title = f"{st_full} School Safety Rankings by City & District | {SITE_NAME}"
    description = (
        f"Which {st_full} cities and school districts have the safest schools, going by what they reported? Rankings built "
        f"from federal incident data across {n_schools:,} schools, with typical home values for "
        f"each ranked city."
    )

    def city_rows(rows):
        out = []
        for i, c in enumerate(rows, 1):
            afford = f"{_money(c['zhvi_latest'])}" if c["zhvi_latest"] is not None else "—"
            out.append(
                f'<tr><td style="color:{COLORS["mutedSolid"]};">{i}</td>'
                f'<td><a href="{city_url(state, _slug_for(state, c["geo_key"]))}" style="font-weight:600;text-decoration:none;">{_e(pretty_city(c["display_name"]))}</a></td>'
                f'<td style="text-align:right;">{_rate(c["avg_serious_per_1k"])}</td>'
                f'<td style="text-align:right;">{round(c["percentile_rank"])}</td>'
                f'<td style="text-align:right;color:{COLORS["mutedSolid"]};">{c["n_scoreable"]} of {c["n_schools"]}</td>'
                f'<td style="text-align:right;">{afford}</td></tr>'
            )
        return "".join(out)

    def district_rows(rows):
        out = []
        for i, d in enumerate(rows, 1):
            out.append(
                f'<tr><td style="color:{COLORS["mutedSolid"]};">{i}</td>'
                # Was plain text. district_url + the shared slug map make this
                # the main inbound path to the district tier.
                f'<td><a href="{district_url(state, _district_slug_for(state, d["geo_key"]))}" '
                f'style="font-weight:600;text-decoration:none;">{_e(pretty_district(d["display_name"]))}</a></td>'
                f'<td style="text-align:right;">{_rate(d["avg_serious_per_1k"])}</td>'
                f'<td style="text-align:right;">{round(d["percentile_rank"])}</td>'
                f'<td style="text-align:right;color:{COLORS["mutedSolid"]};">{d["n_scoreable"]} of {d["n_schools"]}</td></tr>'
            )
        return "".join(out)

    az = "".join(
        f'<a href="{city_url(state, _slug_for(state, k))}" style="font-size:13px;text-decoration:none;'
        f'display:inline-block;margin:0 14px 8px 0;">{_e(d)}</a>'
        for k, d in all_cities
    )

    # Every district, not just the ranked ones. The ranked table is capped at
    # 25 and only 2,429 districts nationally clear the rankable gate, so
    # without this ~16K district pages would be reachable only from their own
    # schools' pages — a deeper crawl path than they deserve, since the
    # district is the entity people search by name.
    az_districts = "".join(
        f'<a href="{district_url(state, slug)}" style="font-size:13px;text-decoration:none;'
        f'display:inline-block;margin:0 14px 8px 0;">{_e(name)}</a>'
        for name, slug in all_districts
    )

    ranked_cities_section = ""
    if cities:
        ranked_cities_section = f"""
  <section>
    <h2>Cities in {_e(st_full)} with the lowest reported incident rates</h2>
    <p style="font-size:12.5px;color:{COLORS["mutedSolid"]};margin:0 0 10px;">Percentile is against all ranked U.S.
    cities (higher = fewer reported serious incidents). Only cities with at least 5 schools whose reporting is
    complete enough to score are ranked. Home value is Zillow's ZHVI.</p>
    <div style="overflow-x:auto;"><table><thead><tr><th scope="col">#</th><th scope="col">CITY</th><th scope="col" style="text-align:right;">SERIOUS PER 1,000</th><th scope="col" style="text-align:right;">SAFETY PCTL</th>
    <th scope="col" style="text-align:right;">SCHOOLS</th><th scope="col" style="text-align:right;">HOME VALUE</th></tr></thead>
    <tbody>{city_rows(cities)}</tbody></table></div>
  </section>"""

    districts_section = ""
    if districts:
        districts_section = f"""
  <section>
    <h2>Districts with the lowest reported incident rates</h2>
    <div style="overflow-x:auto;"><table><thead><tr><th scope="col">#</th><th scope="col">DISTRICT</th><th scope="col" style="text-align:right;">SERIOUS PER 1,000</th><th scope="col" style="text-align:right;">SAFETY PCTL</th>
    <th scope="col" style="text-align:right;">SCHOOLS</th></tr></thead>
    <tbody>{district_rows(districts)}</tbody></table></div>
  </section>"""

    # Reviewed editorial fragment, if one exists for this state. Loaded from
    # disk by generate_geo_pages rather than generated here — the drafting
    # pipeline (pipeline/editorial.py) is deliberately a separate, reviewed
    # step, so page generation only ever reads what a human left in place.
    editorial_section = f"<section>{editorial}</section>" if editorial.strip() else ""

    body = f"""
  <div class="crumbs"><a href="/states">All states</a> › {_e(st_full)}</div>
  <h1>{_e(st_full)} school safety</h1>
  <p style="font-size:14px;color:{COLORS["mutedSolid"]};margin:0;">City and district rankings from federal incident
  data · {_e(year)} collection</p>
  <div class="chips">
    <div class="chip"><b>{n_schools:,}</b><span>SCHOOLS</span></div>
    <div class="chip"><b>{n_scoreable:,}</b><span>WITH A SCORE</span></div>
    <div class="chip"><b>{len(cities)}</b><span>RANKED CITIES</span></div>
  </div>
  {editorial_section}
  {ranked_cities_section}
  {districts_section}
  <section>
    <h2>Every {_e(st_full)} city with schools</h2>
    <div>{az}</div>
  </section>
  <section>
    <h2>Every {_e(st_full)} school district</h2>
    <div>{az_districts}</div>
  </section>
"""
    extra_head = (
        _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "Place",
                "name": st_full,
                "url": f"{BASE_URL}{state_url(state)}",
                "address": {
                    "@type": "PostalAddress",
                    "addressRegion": state,
                    "addressCountry": "US",
                },
            }
        )
        + "\n"
        + _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "Dataset",
                "name": f"{st_full} school safety scores and transparency grades",
                "description": (
                    f"Safety scores and reporting-transparency grades for {n_schools:,} public "
                    f"schools in {st_full}, from the federal Civil Rights Data Collection."
                ),
                "url": f"{BASE_URL}{state_url(state)}",
                "isBasedOn": ["https://civilrightsdata.ed.gov/", "https://nces.ed.gov/ccd/"],
                "temporalCoverage": year,
                "spatialCoverage": {"@type": "Place", "name": st_full},
            }
        )
        + "\n"
        + _ld_script(
            breadcrumb_ld(
                [
                    ("Home", f"{BASE_URL}/"),
                    (st_full, f"{BASE_URL}{state_url(state)}"),
                ]
            )
        )
    )
    return _page(title, description, state_url(state), body, extra_head=extra_head)


def render_states_index(states: list, year: str) -> str:
    title = f"School Safety by State — Rankings & Data | {SITE_NAME}"
    description = (
        "Compare school safety across all U.S. states: federal incident-data safety percentiles, "
        "school counts, and links to city-by-city rankings in every state."
    )
    trs = "".join(
        f'<tr><td style="color:{COLORS["mutedSolid"]};">{i}</td>'
        f'<td><a href="{state_url(s["state"])}" style="font-weight:600;text-decoration:none;">{_e(state_name(s["state"]))}</a></td>'
        f'<td style="text-align:right;">{_rate(s["avg_serious_per_1k"])}</td>'
        f'<td style="text-align:right;">{round(s["percentile_rank"]) if s["percentile_rank"] is not None else "—"}</td>'
        f'<td style="text-align:right;color:{COLORS["mutedSolid"]};">{s["n_scoreable"]:,} of {s["n_schools"]:,}</td></tr>'
        for i, s in enumerate(states, 1)
    )
    body = f"""
  <h1>School safety by state</h1>
  <p style="font-size:14px;color:{COLORS["mutedSolid"]};margin:0 0 14px;">Lowest reported serious-incident rate first ·
  percentile is against other states · {_e(year)} collection</p>
  <section>
    <div style="overflow-x:auto;"><table><thead><tr><th scope="col">#</th><th scope="col">STATE</th><th scope="col" style="text-align:right;">SERIOUS PER 1,000</th><th scope="col" style="text-align:right;">SAFETY PCTL</th>
    <th scope="col" style="text-align:right;">SCHOOLS WITH A SCORE</th></tr></thead><tbody>{trs}</tbody></table></div>
  </section>
"""
    return _page(title, description, "/states", body)


# ------------------------------------------------------- methodology page ----

_FAQ = [
    (
        "What does the safety score mean?",
        "It's a percentile from 0 to 100 — higher is safer. A 78 means this school's "
        "severity-weighted incident rate is lower than 78% of scored U.S. schools. It is not a "
        "letter grade or a pass/fail line.",
    ),
    (
        "Where does the data come from?",
        "The U.S. Department of Education's Civil Rights Data Collection (CRDC) — mandatory "
        "reporting by nearly every public school — plus NCES Common Core of Data for school "
        "directory and enrollment information, and Zillow's Home Value Index for the "
        "home-price cross-reference on city pages.",
    ),
    (
        "Why does a school show no safety score?",
        "Because its record doesn't support one. We publish a score only for schools graded A or "
        "B for transparency. A school that reported almost nothing has told us nothing about how "
        "safe it is, and scoring it anyway would rank it among the safest in the country — which "
        "is exactly backwards. About 42% of schools have no score for this reason.",
    ),
    (
        "What is the transparency grade?",
        "An A–F measure of how much a school's own reporting supports a claim about its safety, "
        "separate from how many incidents it had. A school with many reported incidents can earn "
        "an A: it told us what happened. A school that reported nothing cannot, however clean "
        "the row looks.",
    ),
    (
        "My child's school reported zero incidents. Are you calling it a liar?",
        "No. For a small school a genuine zero is common, and those schools are graded C — not "
        "evidence of safety, but not implausible either. A D or an E means even low-reporting "
        "schools of the same size and grade range across the country report several incidents, "
        "or ten or more, and this one reported almost none. That is a statement about the record, not an "
        "accusation about the school.",
    ),
    (
        "Can I use this to pick a home or advise clients?",
        "It's built for exactly that research — comparing schools, cities, and districts on the "
        "same footing, with home values alongside. But it reflects what schools reported in a "
        "federal collection year, not everything that happened. Treat it as one strong input "
        "next to school visits, local knowledge, and your own judgment — not a verdict.",
    ),
]


def render_methodology_page(reference_table: str = "") -> str:
    title = f"How Scores Work — Methodology & Data Sources | {SITE_NAME}"
    description = (
        "How School Safety Index turns federal CRDC incident data into safety scores and "
        "transparency grades: severity weighting, small-school statistics, non-reporter "
        "detection, and honest limitations."
    )
    faq_html = "".join(
        f"<h2>{_e(q)}</h2><p style='font-size:14px;line-height:1.6;margin:0 0 4px;'>{_e(a)}</p>"
        for q, a in _FAQ
    )
    faq_ld = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": a},
            }
            for q, a in _FAQ
        ],
    }
    import json

    extra_head = (
        '<script type="application/ld+json">\n'
        + json.dumps(faq_ld, indent=2).replace("</", "<\\/")
        + "\n</script>"
    )

    body = f"""
  <h1>How our scores work</h1>
  <p style="font-size:14.5px;line-height:1.6;">Every number on this site traces back to data schools are federally
  required to report. Nothing is crowdsourced, estimated from news coverage, or guessed by an algorithm trained on
  reviews. Here is exactly what we do with that data — including what it can't tell you.</p>

  <section>
    <h2>The safety score, step by step</h2>
    <ol style="font-size:14px;line-height:1.7;padding-left:20px;margin:0;">
      <li><strong>Count what's hard to hide.</strong> Serious incidents — weapons, physical attacks, arrests,
      law-enforcement referrals — are weighted 6×. Moderate incidents 2×. Minor conduct issues 0.5×. A school with
      200 dress-code writeups is not the same as a school with 20 assaults.</li>
      <li><strong>Normalize per 1,000 students,</strong> so big schools aren't penalized for being big.</li>
      <li><strong>Protect small schools from bad luck.</strong> Rates are statistically shrunk toward the rate of
      similar-sized schools, so one incident at a 90-student school doesn't brand it dangerous.</li>
      <li><strong>Rank nationally.</strong> The final score is a percentile against every school we were able to
      score — higher is safer.</li>
    </ol>
  </section>

  <section>
    <h2>The transparency grade — and why most schools have no score</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;">The most misleading number in school data is a zero
    that never happened. So before scoring a school we ask a narrower, answerable question:
    <strong>does this school's own report support any claim about its safety?</strong></p>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;">For every school we build a comparison group of the
    roughly 1,500 American schools closest to it in enrollment that teach the same grade levels: elementary,
    K-8, middle or high. A school that starts at grade 3 or below counts as elementary if it ends by grade 6, and
    as K-8 if it ends at grade 7 or 8. Within that group
    we look only at the schools that reported <em>something</em>, and take the 25th percentile of their incident
    rate — deliberately a low bar, the rate of a low-reporting peer, not a typical one. Multiplied by the school's
    own enrollment, that gives the number of incidents a low-reporting school its size would have filed. A school
    that reported less than a quarter of that number has not given us evidence of safety, and we cap its grade
    accordingly.</p>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;"><strong>We do not adjust this comparison for
    state.</strong> The share of schools reporting nothing ranges from 13% in Georgia to 96% in Puerto Rico. Those
    are differences in reporting behavior, not in child safety, and hiding them behind a state-level baseline
    would be the opposite of what this site is for.</p>
    <div style="overflow-x:auto;"><table style="margin:6px 0 10px;">
      <thead><tr><th scope="col">GRADE</th><th scope="col">MEANS</th></tr></thead>
      <tbody>
        <tr><td><strong>A</strong></td><td>Reported every federal category, at a rate in line with peers.</td></tr>
        <tr><td><strong>B</strong></td><td>Reported in line with peers, but one or more categories are missing.</td></tr>
        <tr><td><strong>C</strong></td><td>Reported almost nothing — but at this school's size a genuine zero is
          common enough that we can't call it implausible. <em>Not evidence of safety.</em></td></tr>
        <tr><td><strong>D</strong></td><td>Reported almost nothing, and even low-reporting schools its size report at least 3.</td></tr>
        <tr><td><strong>E</strong></td><td>Reported almost nothing, and even low-reporting schools its size report 10 or more.</td></tr>
        <tr><td><strong>F</strong></td><td>No usable record at all.</td></tr>
      </tbody>
    </table></div>
    <p style="font-size:14px;line-height:1.6;margin:0;"><strong>A safety score is published only for A and B.</strong>
    A school that filed nothing scores near-zero on incident rate, so scoring it would rank it among the safest in
    the country. About 42% of schools therefore have no score — that is the method working, not a gap in it.</p>
  </section>

  <section>
    <h2>The bar, in actual numbers</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;">These are the reference rates the grades above were
    computed from — incidents per 1,000 students, at the 25th percentile of reporting peers. Anyone can reproduce
    them from the public CRDC file. We treat a record as too thin when the school files less than a quarter of what its own
    row here implies for its enrollment.</p>
    {reference_table}
    <p style="font-size:13px;line-height:1.6;color:{COLORS["mutedSolid"]};margin:8px 0 0;">Read across: a
    1,200-student high school whose peers report 12.0 per 1,000 would be expected to file about 14 incidents. Filing
    3 or fewer puts it under the quarter mark; the grade then depends on how many incidents are missing in absolute
    terms — 3 or more short is a D, 10 or more short is an E.</p>
  </section>

  <section>
    <h2>City and state rankings</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;">City, district, and state pages aggregate the
    size-adjusted serious-incident rates of their scored schools (simple average), never averaging percentiles,
    which is statistically invalid, and rank
    each geography against its own peers. A city is only ranked when at least 5 of its schools have reporting
    complete enough to score — we show "why no ranking" honestly instead of ranking on thin evidence. City pages also show Zillow's
    typical home value, so safety can be weighed against price — see the
    <a href="/guide/affordable-safe-schools">Affordable &amp; Safe guide</a>.</p>
  </section>

  <section>
    <h2>Honest limitations</h2>
    <ul style="font-size:14px;line-height:1.7;padding-left:20px;margin:0;">
      <li>Scores reflect <strong>reported</strong> incidents in a federal collection year. Real incidents are
      undercounted everywhere; that's exactly why the transparency grade exists.</li>
      <li>The current data is the 2021-22 collection — a school year affected by the pandemic, with attendance
      patterns unlike a normal year. It is the most recent CRDC available. Trends will appear as more years load.</li>
      <li><strong>We under-flag on purpose.</strong> The comparison bar is built from what schools actually file,
      and those schools are themselves partly non-reporters — so the bar is biased low. We only flag records that
      are implausible even by that permissive standard.</li>
      <li>Fully-virtual schools have no campus, so a genuine zero is expected. NCES does not currently publish a
      virtual flag we can load, so we identify them by name — imperfectly. A cyber school graded D or E is very
      likely reporting correctly.</li>
      <li>This is <strong>not a prediction</strong> of what will happen to any student, and not a substitute for
      visiting a school or talking to its community.</li>
    </ul>
    <p style="font-size:14px;line-height:1.6;margin:10px 0 0;">The fuller version of this — including the strongest
    arguments <em>against</em> publishing school safety data at all — is on the
    <a href="/limitations">limitations and objections page</a>.</p>
  </section>

  {faq_html}
"""
    return _page(title, description, "/methodology", body, extra_head=extra_head)


def render_reference_table(rows: list[tuple[str, list[float | None]]], anchors: list[int]) -> str:
    """The published peer reference rates.

    Rendered from the values actually stored on `scores`, not recomputed, so
    the table can never drift from the grades it explains. This is the single
    most credibility-building artifact on the site: a reader can reproduce it
    from the public CRDC file in ten lines of pandas.
    """
    head = "".join(f'<th scope="col" style="text-align:right;">{a:,}</th>' for a in anchors)
    body = "".join(
        "<tr><td style='font-weight:600;'>{}</td>{}</tr>".format(
            _e(level.title()),
            "".join(
                f'<td style="text-align:right;">{v:.1f}</td>'
                if v is not None
                else '<td style="text-align:right;">—</td>'
                for v in values
            ),
        )
        for level, values in rows
    )
    return (
        f'<div style="overflow-x:auto;"><table><thead><tr><th scope="col">SCHOOL TYPE</th>{head}</tr>'
        "<tr><th></th>"
        + "".join('<th scope="col" style="text-align:right;font-weight:400;">students</th>' for _ in anchors)
        + f"</tr></thead><tbody>{body}</tbody></table></div>"
    )


def peer_reference_table(conn, anchors=(100, 300, 500, 800, 1200, 1800)) -> str:
    """Pull the reference curve out of `scores.peer_reference_rate`."""
    rows = []
    for level in ("elementary", "k-8", "middle", "high"):
        values = []
        for anchor in anchors:
            row = conn.execute(
                """
                SELECT sc.peer_reference_rate
                FROM scores sc
                JOIN school_years sy USING (nces_school_id, school_year)
                WHERE sc.peer_cohort LIKE ? || '|%'
                  AND sc.peer_reference_rate IS NOT NULL
                ORDER BY ABS(sy.enrollment - ?)
                LIMIT 1
                """,
                (level, anchor),
            ).fetchone()
            values.append(row[0] if row else None)
        # Scores from before 1.1.0 have no K-8 group; skip the row, not dashes.
        if any(v is not None for v in values):
            rows.append((level, values))
    return render_reference_table(rows, list(anchors))


_LIMITATIONS_FAQ = [
    (
        "Isn't this data racially biased?",
        "Arrests and law-enforcement referrals — the categories we weight most heavily — have the "
        "best-documented racial disparities in the entire collection. A school is partly being "
        "measured on its own discipline practices. We exclude suspensions and expulsions from the "
        "score entirely, publish the severity mix so you can see what a score is made of, and "
        "treat this as a real limitation rather than a solved problem.",
    ),
    (
        "Schools under-report. Doesn't that make the whole thing meaningless?",
        "It would, if we scored every school. That's why the transparency grade exists and why "
        "about 42% of schools have no safety score at all. The share of schools reporting nothing "
        "ranges from 13% in Georgia to 96% in Puerto Rico — we surface that rather than "
        "normalizing it away.",
    ),
    (
        "Should sites publish school safety data at all?",
        "It's a fair question and the strongest objection on this page. Our answer: the data is "
        "already public and already federally mandated. What wasn't available was a comparison — "
        "and a number without a comparison is what actually misleads people. We try to earn that "
        "by refusing to score thin records, showing denominators, and publishing the method.",
    ),
]


def render_limitations_page() -> str:
    """The objections page.

    Exists for two audiences at once: a skeptical reader deciding whether to
    trust the site, and the professional counterparties (associations, MLSs,
    portals) whose first question is always some version of "isn't this data
    biased?". Each objection is stated in its strongest form BEFORE the
    response — an objections page that strawmans its objections is worth less
    than no page at all.
    """
    title = f"Limitations & Objections — What This Data Can't Tell You | {SITE_NAME}"
    description = (
        "The strongest arguments against school safety data — racial bias in discipline "
        "reporting, systematic under-reporting, self-report bias, and whether this should be "
        "published at all — and how School Safety Index answers each."
    )
    faq_ld = _ld_script(
        {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                for q, a in _LIMITATIONS_FAQ
            ],
        }
    )

    body = """
  <div class="crumbs"><a href="/">Home</a> › Limitations &amp; objections</div>
  <h1>What this data can't tell you</h1>
  <p style="font-size:14.5px;line-height:1.6;max-width:70ch;">Every objection below is one we think is
  serious. They are stated here in their strongest form, before our response, because an objections page
  that argues with a weakened version of the objection isn't worth reading. If you only read one section,
  read the fourth.</p>

  <section>
    <h2>1. The underlying data carries the bias of school discipline</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;"><strong>The objection.</strong> Arrests and
    referrals to law enforcement are the incident categories with the best-documented racial disparities in
    American schools. Two schools with identical student behavior can produce very different numbers depending
    on whether administrators call police. A score built on those counts partly measures how a school
    <em>polices</em> its students, not how safe it is — and it will systematically disadvantage schools
    serving Black and disabled students, who are referred and arrested at higher rates.</p>
    <p style="font-size:14px;line-height:1.6;margin:0;"><strong>What we do about it.</strong> Suspensions,
    expulsions and corporal punishment — the most discretionary responses — are excluded from the safety score
    entirely. Every school page shows the severity mix behind its score, so a score driven by arrests is
    visibly different from one driven by weapons or assaults. What we do <em>not</em> claim is that this
    solves the problem. It doesn't. A reader comparing two schools should look at what kinds of incidents
    each reported, not only at the number.</p>
  </section>

  <section>
    <h2>2. Under-reporting is pervasive, and worse in some places than others</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;"><strong>The objection.</strong> Schools
    self-report to CRDC once every two years, with no audit. A large share report implausibly little. Any
    ranking built on that data mostly ranks reporting diligence, and quietly rewards the schools that
    disclose least.</p>
    <p style="font-size:14px;line-height:1.6;margin:0;"><strong>What we do about it.</strong> This is the
    objection the site is built around. We compare each school's reporting to ~1,500 schools of its size and
    grade range nationally, and refuse to publish a safety score for any school whose record doesn't support
    one — about 42% of them. The share of schools reporting nothing ranges from 13% in Georgia to 96% in
    Puerto Rico, and we deliberately do not adjust for state, because doing so would define each state's
    reporting culture as its own normal. See the <a href="/methodology">methodology</a> for the exact test.</p>
  </section>

  <section>
    <h2>3. We can only catch under-reporting that is extreme</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;"><strong>The objection.</strong> The bar you
    compare schools against is itself built from self-reported data. If most schools under-report, the bar is
    too low, and a school that under-reports moderately sails past it with an A.</p>
    <p style="font-size:14px;line-height:1.6;margin:0;"><strong>This is correct and we don't have a fix.</strong>
    The comparison is circular by construction, so it is biased toward leniency: we only flag records that are
    implausible even by the permissive standard of what schools actually file. <strong>We under-flag on
    purpose.</strong> An A means "this record is consistent with its peers," not "this record is complete and
    true." Read it that way.</p>
  </section>

  <section>
    <h2>4. Maybe this shouldn't be published at all</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;"><strong>The objection.</strong> Publishing
    school-level safety comparisons can accelerate the decline of schools already struggling — families with
    the means to leave do, enrollment and funding follow, and the ranking becomes self-fulfilling. The
    families least able to act on the information bear the cost of it being public. Several major real-estate
    platforms removed crime and safety layers for versions of this reason.</p>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;"><strong>Our answer, and its limits.</strong> This
    data is already public and already federally mandated; what was missing was a comparison. A raw incident
    count with nothing to compare it to is what actually misleads a parent — it looks like a fact and behaves
    like an insinuation. We think the honest response to "this could be misused" is to build against misuse:
    no score for thin records, denominators shown everywhere, no "worst schools" page, no predictive claims,
    and a published method anyone can check.</p>
    <p style="font-size:14px;line-height:1.6;margin:0;">That is a position, not a proof. If you think a
    school's page here is wrong or unfair, we would rather hear it than not.</p>
  </section>

  <section>
    <h2>Also true, and less argued about</h2>
    <ul style="font-size:14px;line-height:1.7;padding-left:20px;margin:0;">
      <li>The current data is the <strong>2021-22 collection</strong> — a pandemic-affected school year, and
      the most recent CRDC released. It describes a year that has ended.</li>
      <li>Fully-virtual schools have no campus, so a zero is genuine. NCES publishes no virtual flag we can
      load, so we identify them by name and get it wrong sometimes.</li>
      <li>One collection year means <strong>no trends</strong>. A single year cannot distinguish a bad year
      from a bad school.</li>
      <li>This is not a prediction about any individual student, and not a substitute for visiting.</li>
    </ul>
  </section>
"""
    return _page(title, description, "/limitations", body, extra_head=faq_ld)


_LEVEL_LABEL = {"cities": "cities", "districts": "school districts", "states": "states"}
_LEVEL_SINGULAR = {"cities": "city", "districts": "district", "states": "state"}


def _geo_link(level: str, row: dict) -> str:
    """Link a ranking row to the geo page it describes.

    RankingsPage.jsx sent these to `/?q={name}&state={st}` — a search query,
    not the page. That was the only destination available client-side before
    the district tier existed; now every row has a real one.
    """
    st, name = row["state"], row["display_name"]
    if level == "cities":
        slug = _slug_for(st, row["geo_key"])
        return (
            (
                f'<a href="{city_url(st, slug)}" style="font-weight:600;text-decoration:none;">'
                f"{_e(pretty_city(name))}</a>"
            )
            if slug
            else _e(pretty_city(name))
        )
    if level == "districts":
        slug = _district_slug_for(st, row["geo_key"])
        return (
            (
                f'<a href="{district_url(st, slug)}" style="font-weight:600;text-decoration:none;">'
                f"{_e(pretty_district(name))}</a>"
            )
            if slug
            else _e(pretty_district(name))
        )
    return f'<a href="{state_url(st)}" style="font-weight:600;text-decoration:none;">{_e(state_name(st))}</a>'


def render_rankings_page(level, state, rows, year, states_with_rankings=None) -> str:
    """A lowest-reported-rate leaderboard, nationally or within one state.

    /rankings was linked from the nav of every generated page AND listed in the
    sitemap while being SPA-only, so a crawler following it got a 1.4KB empty
    shell carrying the homepage's title. PR-1 pulled it from the sitemap as a
    stopgap; this gives it real content instead.

    Every row links to the geo page it describes, which also makes these the
    top of the crawl path into the city and district tiers.
    """
    label = _LEVEL_LABEL[level]
    scope = state_name(state) if state else "the United States"
    path = f"/rankings/{level}" + (f"/{state.lower()}" if state else "")
    title = f"{label.title()} in {scope} by Reported School Incident Rate | {SITE_NAME}"
    description = (
        f"Which {label} in {scope} have the safest schools, going by what they reported? Ranked on federal incident data from "
        f"the {year} Civil Rights Data Collection, with the number of schools in each that have "
        f"reporting complete enough to score."
    )

    if not rows:
        body_rows = (
            f'<div class="note"><strong>Nothing ranked here yet.</strong> A '
            f"{_LEVEL_SINGULAR[level]} is ranked only when at least 5 of its schools have data "
            f"complete enough to score, and none in {_e(scope)} currently clear that bar. See "
            f'<a href="/methodology">how we score</a>.</div>'
        )
    else:
        show_state_col = (not state) and level != "states"
        trs = "".join(
            f'<tr><td style="color:{COLORS["mutedSolid"]};">{i}</td>'
            f"<td>{_geo_link(level, r)}</td>"
            + (
                f'<td style="color:{COLORS["mutedSolid"]};font-size:12.5px;">{_e(r["state"])}</td>'
                if show_state_col
                else ""
            )
            + f'<td style="text-align:right;">{_rate(r["avg_serious_per_1k"])}</td>'
            + f'<td style="text-align:right;">{round(r["percentile_rank"])}</td>'
            + f'<td style="text-align:right;color:{COLORS["mutedSolid"]};">'
            f"{r['n_scoreable']} of {r['n_schools']}</td>"
            + (f'<td style="text-align:right;">{_money(r["zhvi_latest"])}</td>' if level == "cities" else "")
            + "</tr>"
            for i, r in enumerate(rows, 1)
        )
        state_th = '<th scope="col">STATE</th>' if show_state_col else ""
        zhvi_th = '<th scope="col" style="text-align:right;">HOME VALUE</th>' if level == "cities" else ""
        body_rows = (
            f'<div style="overflow-x:auto;"><table><thead><tr><th scope="col">#</th><th scope="col">{_LEVEL_SINGULAR[level].upper()}</th>{state_th}'
            '<th scope="col" style="text-align:right;">SERIOUS PER 1,000</th>'
            '<th scope="col" style="text-align:right;">SAFETY PCTL</th>'
            f'<th scope="col" style="text-align:right;">SCHOOLS SCORED</th>{zhvi_th}</tr></thead>'
            f"<tbody>{trs}</tbody></table></div>"
        )

    others = " · ".join(
        f'<a href="/rankings/{lvl}{"/" + state.lower() if state else ""}">{_LEVEL_LABEL[lvl].capitalize()}</a>'
        for lvl in ("cities", "districts", "states")
        if lvl != level and not (state and lvl == "states")
    )
    by_state = ""
    if not state and level != "states" and states_with_rankings:
        links = " ".join(
            f'<a href="/rankings/{level}/{st.lower()}" style="font-size:13px;'
            f'text-decoration:none;display:inline-block;margin:0 12px 8px 0;">'
            f"{_e(state_name(st))}</a>"
            for st in states_with_rankings
        )
        by_state = f"<section><h2>By state</h2><div>{links}</div></section>"

    in_scope = "" if not state else f" in {_e(scope)}"
    body = f"""
  <div class="crumbs"><a href="/">Home</a> › <a href="/rankings">Rankings</a> › {_e(label.capitalize())}{in_scope}</div>
  <h1>Lowest reported serious-incident rates: {_e(label)} in {_e(scope)}</h1>
  <p style="font-size:14px;color:{COLORS["mutedSolid"]};margin:0 0 4px;">Ranked on reported serious-incident
  rates from the {_e(year)} federal collection · higher percentile = fewer reported serious incidents.
  Serious per 1,000 is the average of its scored schools' rates per 1,000 students, adjusted for school size.</p>
  <p style="font-size:13px;color:{COLORS["mutedSolid"]};margin:0;">Only {_e(label)} with at least 5 schools whose
  reporting is complete enough to score appear here. We check that reports look complete, not that they are true — see <a href="/methodology">how we score</a> and
  <a href="/limitations">what this data can't tell you</a>.</p>
  <section>
    <h2>{len(rows):,} ranked {_e(label)}{in_scope}</h2>
    {body_rows}
  </section>
  {by_state}
  <section><h2>Other rankings</h2><p style="font-size:14px;margin:0;">{others}</p></section>
"""
    extra_head = _ld_script(
        breadcrumb_ld(
            [
                ("Home", f"{BASE_URL}/"),
                ("Rankings", f"{BASE_URL}/rankings"),
                (label.capitalize() + (f" in {scope}" if state else ""), f"{BASE_URL}{path}"),
            ]
        )
    )
    return _page(title, description, path, body, extra_head=extra_head)


def render_rankings_index(counts: dict, year: str) -> str:
    """/rankings — the hub. Was SPA-only and content-free."""
    cards = "".join(
        f'<li><a href="/rankings/{lvl}"><strong>{_LEVEL_LABEL[lvl].capitalize()}</strong></a> — '
        f"{counts.get(lvl, 0):,} ranked</li>"
        for lvl in ("states", "districts", "cities")
    )
    body = f"""
  <div class="crumbs"><a href="/">Home</a> › Rankings</div>
  <h1>School safety rankings</h1>
  <p style="font-size:14.5px;line-height:1.6;max-width:65ch;">Places ranked by their schools'
  reported serious-incident rates, lowest first, from the {_e(year)} federal collection. A city, district or state appears only
  when at least 5 of its schools have reporting complete enough to score — see
  <a href="/methodology">how we score</a>.</p>
  <section>
    <h2>Browse rankings</h2>
    <ul style="font-size:15px;line-height:2;margin:0;padding-left:20px;">{cards}</ul>
  </section>
"""
    return _page(
        f"School Safety Rankings — Cities, Districts & States by Reported Incident Rate | {SITE_NAME}",
        "US cities, school districts and states ranked by reported serious-incident rates in "
        "their schools, lowest first, built from federal Civil Rights Data Collection data.",
        "/rankings",
        body,
    )


def render_collection_index(kind: str, per_state: list, year: str) -> str:
    """A real page at /districts and /cities.

    These paths used to 301 into the generated directory and then 403, because
    `try_files $uri/` matched `districts/` and autoindex is off. The nginx fix
    makes a bare collection path 404; this makes it a useful page instead —
    and it is a second crawl entry into ~18K district and ~18K city pages.
    """
    # Explicit plural/singular pairs. A naive label[:-1] turned "cities" into
    # "citie" and shipped it as an <h1>.
    label, singular = ("school districts", "school district") if kind == "districts" else ("cities", "city")
    rows = "".join(
        f'<tr><td><a href="{state_url(st)}" style="font-weight:600;text-decoration:none;">'
        f"{_e(state_name(st))}</a></td>"
        f'<td style="text-align:right;">{n:,}</td></tr>'
        for st, n in per_state
    )
    total = sum(n for _, n in per_state)
    body = f"""
  <div class="crumbs"><a href="/">Home</a> › {_e(label.title())}</div>
  <h1>Every US {_e(singular)} with school safety data</h1>
  <p style="font-size:14.5px;line-height:1.6;max-width:65ch;">We publish a page for each of
  the {total:,} {_e(label)} that contain at least one public school in the {_e(year)} federal
  collection — including the ones we cannot rank, which show what their schools did and
  didn't report instead of a percentile.</p>
  <section>
    <h2>By state</h2>
    <div style="overflow-x:auto;"><table><thead><tr><th scope="col">STATE</th>
    <th scope="col" style="text-align:right;">{_e(label.upper())}</th></tr></thead>
    <tbody>{rows}</tbody></table></div>
  </section>
"""
    return _page(
        f"All US {label.title()} — School Safety Data | {SITE_NAME}",
        f"Browse school safety data for every US {singular} with public schools, "
        f"built from the federal Civil Rights Data Collection.",
        f"/{kind}",
        body,
        extra_head=_ld_script(
            breadcrumb_ld(
                [
                    ("Home", f"{BASE_URL}/"),
                    (label.title(), f"{BASE_URL}/{kind}"),
                ]
            )
        ),
    )


def render_affordable_safe_guide(rows: list, year: str) -> str:
    """The Affordable & Safe guide, pre-rendered.

    Was SPA-only, and that broke visibly once the homepage got pre-rendered
    content injected into `dist/index.html` — which is *also* nginx's SPA
    fallback target. Every SPA-only route therefore served the homepage's
    body, so /guide/affordable-safe-schools dead-ended on the homepage for
    anyone (and any crawler) that didn't get React mounted. Pre-rendering it
    removes the dependency entirely, the same fix applied to /rankings.
    """
    trs = "".join(
        f'<tr><td style="color:{COLORS["mutedSolid"]};">{i}</td>'
        f'<td><a href="{city_url(r["state"], _slug_for(r["state"], r["geo_key"]))}" '
        f'style="font-weight:600;text-decoration:none;">{_e(pretty_city(r["display_name"]))}</a></td>'
        f'<td style="color:{COLORS["mutedSolid"]};font-size:12.5px;">{_e(r["state"])}</td>'
        f'<td style="text-align:right;">{_rate(r["avg_serious_per_1k"])}</td>'
        f'<td style="text-align:right;">{round(r["percentile_rank"])}</td>'
        f'<td style="text-align:right;">{_money(r["zhvi_latest"])}</td>'
        f'<td style="text-align:right;color:{COLORS["mutedSolid"]};">'
        f"{r['n_scoreable']} of {r['n_schools']}</td></tr>"
        for i, r in enumerate(rows, 1)
    )
    table = (
        (
            '<div style="overflow-x:auto;"><table><thead><tr><th scope="col">#</th><th scope="col">CITY</th><th scope="col">STATE</th>'
            '<th scope="col" style="text-align:right;">SERIOUS PER 1,000</th>'
            '<th scope="col" style="text-align:right;">SAFETY PCTL</th>'
            '<th scope="col" style="text-align:right;">TYPICAL HOME VALUE</th>'
            '<th scope="col" style="text-align:right;">SCHOOLS SCORED</th></tr></thead>'
            f"<tbody>{trs}</tbody></table></div>"
        )
        if rows
        else (
            '<div class="note">No cities currently clear both filters. A city needs at '
            "least 5 schools with reporting we can score AND a Zillow home-value match.</div>"
        )
    )

    body = f"""
  <div class="crumbs"><a href="/">Home</a> › Affordable &amp; Safe</div>
  <h1>Affordable and safe: the cheapest quarter of cities, ranked by reported school incident rate</h1>
  <p style="font-size:14.5px;line-height:1.6;max-width:65ch;">This is a filter, not a
  blended score. We take the cities in the cheapest 25% by Zillow's typical home value,
  then rank <em>those</em> by school safety percentile. Combining price and safety into
  one number would hide the trade-off you are actually trying to see, so we don't.</p>
  <p style="font-size:13px;color:{COLORS["mutedSolid"]};margin:0;">Safety percentile is
  against all ranked U.S. cities, from the {_e(year)} federal collection · a city appears
  only when at least 5 of its schools have reporting complete enough to score.</p>
  <section>
    <h2>{len(rows)} cities in the cheapest quartile, lowest reported incident rate first</h2>
    {table}
  </section>
  <section>
    <h2>How to read this</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;">A high safety percentile here
    means the schools in that city reported fewer serious incidents per 1,000 students than
    most ranked cities — as reported. It is not a prediction, and it says nothing about a
    school we could not score. Home value is Zillow's ZHVI for the city, not a school-zone
    figure, so a cheap city can still contain expensive attendance zones.</p>
    <p style="font-size:14px;line-height:1.6;margin:0;">See <a href="/methodology">how we
    score</a> and <a href="/limitations">what this data can't tell you</a>.</p>
  </section>
"""
    return _page(
        f"Affordable &amp; Safe — Cheapest Cities by Reported School Incident Rate | {SITE_NAME}",
        "Cities in the cheapest quartile by typical home value, ranked by school safety "
        "from federal incident data. A filter, not a blended score.",
        "/guide/affordable-safe-schools",
        body,
        extra_head=_ld_script(
            breadcrumb_ld(
                [
                    ("Home", f"{BASE_URL}/"),
                    ("Affordable & Safe", f"{BASE_URL}/guide/affordable-safe-schools"),
                ]
            )
        ),
    )


def render_404_page() -> str:
    """The target of nginx's `error_page 404`.

    Exists because every unknown URL used to return 200 with the SPA shell — a
    soft 404, which tells a crawler that every path on the domain is a valid
    page with the homepage's title. Deliberately routes onward: a 404 is most
    often a stale link to a school or city page, so the useful thing is a way
    back into the corpus, not an apology.
    """
    body = """
  <h1 style="font-family:'Zilla Slab',Georgia,serif;font-size:32px;margin:0 0 12px;">
    We couldn't find that page</h1>
  <p style="font-size:15.5px;color:#5F706C;max-width:60ch;">
    The link may be out of date, or the school may not be in the federal
    collection we publish. These are good places to pick the trail back up:</p>
  <ul style="font-size:15.5px;line-height:1.9;">
    <li><a href="/">Search for a school by name, district, or city</a></li>
    <li><a href="/states">Browse every state</a></li>
    <li><a href="/methodology">How the safety score and transparency grade work</a></li>
  </ul>
"""
    return _page(
        "Page not found",
        "That page doesn't exist. Search for a school, or browse safety scores by state.",
        "/404",
        body,
    )


HOME_MARKER_START = "<!-- ssi:prerendered-home:start -->"
HOME_MARKER_END = "<!-- ssi:prerendered-home:end -->"
HOME_HEAD_START = "<!-- ssi:home-head:start -->"
HOME_HEAD_END = "<!-- ssi:home-head:end -->"


def _replace_marked(text: str, start_marker: str, end_marker: str, block: str, anchor: str) -> str:
    """Swap a marked block, or insert it before `anchor` if absent.

    Both injected regions need this: without it a second `generate-geo-pages`
    run appends a duplicate instead of updating in place.

    Removal consumes the newline that followed the end marker, and `block`
    supplies its own — otherwise every run leaves one more blank line than the
    last and the file never converges. Not cosmetic: "running it twice is a
    no-op" is the property that makes this safe to call from a deploy step.
    """
    start = text.find(start_marker)
    if start != -1:
        end = text.find(end_marker)
        if end != -1:
            after = end + len(end_marker)
            if text[after : after + 1] == "\n":
                after += 1
            text = text[:start] + text[after:]
    return text.replace(anchor, f"{block}\n{anchor}", 1)


def render_home_content(state_codes: list[str], n_schools: int, year: str) -> str:
    """The crawlable body of the homepage, injected into the SPA shell.

    Why this shape rather than a separate home.html: `dist/index.html` is also
    nginx's SPA fallback target, so replacing it would break every client-side
    route. React 18's `createRoot().render()` replaces the container's children
    on mount, so putting real content *inside* `<div id="root">` means a
    crawler (and a JS-less reader) sees this, while a browser sees the app the
    instant it hydrates. Nothing here needs JavaScript.
    """
    # Every state that HAS a page, not just the ranked ones — otherwise the
    # five territory pages have no inbound link from the site's root and stay
    # effectively orphaned even though they now exist.
    state_links = "".join(
        f'<li><a href="{state_url(st)}">{_e(state_name(st))}</a></li>'
        for st in sorted(state_codes, key=state_name)
    )
    return f"""{HOME_MARKER_START}
<div style="max-width:780px;margin:0 auto;padding:26px 16px 60px;font-family:'Public Sans',-apple-system,'Segoe UI',sans-serif;color:{COLORS["ink"]};">
  <h1 style="font-family:'Zilla Slab',Georgia,serif;font-size:34px;font-weight:700;margin:0 0 14px;">
    School safety scores for every US public school</h1>
  <p style="font-size:16px;line-height:1.6;max-width:65ch;color:{COLORS["mutedSolid"]};">
    Safety scores and reporting-transparency grades for {n_schools:,} public schools,
    built from the federal Civil Rights Data Collection ({_e(year)}) and NCES school
    directory. Every score shows the incident counts behind it, and schools whose
    reporting we don't find credible are marked rather than scored as safe.</p>
  <p style="font-size:16px;line-height:1.6;max-width:65ch;">
    <a href="/states">Browse safety rankings by state</a> ·
    <a href="/methodology">How the score works</a></p>
  <h2 style="font-family:'Zilla Slab',Georgia,serif;font-size:22px;margin:28px 0 10px;">
    School safety by state</h2>
  <ul style="columns:3;font-size:15px;line-height:1.9;list-style:none;padding:0;">{state_links}</ul>
</div>
{HOME_MARKER_END}"""


def inject_home_content(dist_dir: str, state_codes: list[str], n_schools: int, year: str) -> bool:
    """Put crawlable content into the SPA shell's #root, idempotently.

    Re-running replaces the marked block rather than appending a second copy —
    `generate-geo-pages` is run standalone as well as from deploy.sh, and the
    shell is re-rsynced (marker-free) from the vite build on every deploy, so
    this has to handle both the already-injected and the pristine case.
    """
    path = os.path.join(dist_dir, "index.html")
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8") as f:
        shell = f.read()

    start = shell.find(HOME_MARKER_START)
    if start != -1:
        end = shell.find(HOME_MARKER_END)
        if end == -1:
            return False
        shell = shell[:start] + shell[end + len(HOME_MARKER_END) :]

    content = render_home_content(state_codes, n_schools, year)
    if '<div id="root"></div>' in shell:
        shell = shell.replace('<div id="root"></div>', f'<div id="root">{content}</div>', 1)
    elif '<div id="root">' in shell:
        shell = shell.replace('<div id="root">', f'<div id="root">{content}', 1)
    else:
        return False

    # Dataset is the one that earns its keep here: this genuinely is a dataset
    # with federal provenance, which makes the corpus eligible for Google
    # Dataset Search — a surface none of the competitors are on.
    ld = (
        HOME_HEAD_START
        + "\n"
        + _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": SITE_NAME,
                "url": f"{BASE_URL}/",
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": {"@type": "EntryPoint", "urlTemplate": f"{BASE_URL}/?q={{search_term_string}}"},
                    "query-input": "required name=search_term_string",
                },
            }
        )
        + "\n"
        + _ld_script(
            {
                "@context": "https://schema.org",
                "@type": "Dataset",
                "name": "US public school safety scores and transparency grades",
                "description": (
                    "Per-school safety scores and reporting-transparency grades for US public "
                    "schools, derived from the federal Civil Rights Data Collection and the "
                    "NCES Common Core of Data."
                ),
                "url": f"{BASE_URL}/",
                "creator": {"@type": "Organization", "name": SITE_NAME, "url": f"{BASE_URL}/"},
                "isBasedOn": [
                    "https://civilrightsdata.ed.gov/",
                    "https://nces.ed.gov/ccd/",
                ],
                "temporalCoverage": year,
                "license": f"{BASE_URL}/methodology",
            }
        )
        + "\n"
        + HOME_HEAD_END
    )
    shell = _replace_marked(shell, HOME_HEAD_START, HOME_HEAD_END, ld, "</head>")

    with open(path, "w", encoding="utf-8") as f:
        f.write(shell)
    return True


EDITORIAL_DIR = "data/editorial_published"


def load_editorials(directory: str = EDITORIAL_DIR) -> dict:
    """Reviewed per-state editorial fragments, keyed by state code.

    Deliberately reads from a *published* directory that is separate from the
    drafts `draft-editorial` writes. Promoting a draft is an explicit copy —
    page generation can never pick up unreviewed model output just because it
    happens to be on disk, which is the property `/limitations` implicitly
    promises a reader.

    A missing directory or a missing state is not an error: that state's page
    renders as it did before, so publishing is per-state and reversible.
    """
    published: dict = {}
    if not os.path.isdir(directory):
        return published
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".html"):
            continue
        code = name[:-5].upper()
        with open(os.path.join(directory, name), encoding="utf-8") as f:
            published[code] = f.read().strip()
    return published


# ------------------------------------------------------------- generation ----


def generate_geo_pages(conn, dist_dir: str) -> dict:
    """Write cities/{st}/{slug}.html, states/{st}.html, states.html and
    methodology.html into the built frontend dist dir. nginx's
    `try_files $uri $uri.html` serves them at the extensionless URLs."""
    global _SLUGS, _DISTRICT_SLUGS
    _SLUGS = city_slug_map(conn)
    _DISTRICT_SLUGS = district_slug_map(conn)

    year = conn.execute("SELECT MAX(school_year) FROM scores").fetchone()[0]
    geo_year_row = conn.execute("SELECT MAX(school_year) FROM geo_rankings").fetchone()
    geo_year = geo_year_row[0] if geo_year_row else year

    geo_city = {
        (g["state"], g["geo_key"]): dict(g)
        for g in conn.execute("SELECT * FROM geo_rankings WHERE level='city' AND school_year=?", (geo_year,))
    }

    # ---- city pages ----
    # One pass over all schools, grouped in Python — per-city UPPER(TRIM())
    # queries would re-scan the schools table ~19K times (no index on that
    # expression).
    by_city: dict = {}
    for r in conn.execute(
        """
        SELECT s.nces_school_id, s.name, s.district_name, s.grade_low, s.grade_high,
               s.state, UPPER(TRIM(s.city)) AS city_key,
               sy.enrollment, sc.safety_score, sc.transparency_grade, sc.scoreable
        FROM schools s
        LEFT JOIN scores sc ON sc.nces_school_id = s.nces_school_id AND sc.school_year = ?
        LEFT JOIN school_years sy ON sy.nces_school_id = s.nces_school_id AND sy.school_year = ?
        WHERE s.city IS NOT NULL AND TRIM(s.city) != ''
        """,
        (year, year),
    ):
        d = dict(r)
        by_city.setdefault((d["state"], d["city_key"]), []).append(d)

    cities_written = 0
    for (st, key), slug in _SLUGS.items():
        schools = by_city.get((st, key))
        if not schools:
            continue
        schools.sort(
            key=lambda s: (
                -(s["scoreable"] or 0),
                -(s["safety_score"] if s["safety_score"] is not None else -1e9),
                s["name"],
            )
        )
        geo = geo_city.get((st, key))
        display = pretty_city(geo["display_name"] if geo else key)
        html_doc = render_city_page(st, key, display, geo, schools, year or "")
        out_path = os.path.join(dist_dir, "cities", st.lower())
        os.makedirs(out_path, exist_ok=True)
        with open(os.path.join(out_path, f"{slug}.html"), "w", encoding="utf-8") as f:
            f.write(html_doc)
        cities_written += 1

    # ---- district pages ----
    # One pass over all schools grouped in Python, not 18.5K per-district
    # queries — same reasoning as the city pass above.
    geo_district = {
        (g["state"], g["geo_key"]): dict(g)
        for g in conn.execute(
            "SELECT * FROM geo_rankings WHERE level='district' AND school_year=?",
            (geo_year,),
        )
    }
    by_district: dict = {}
    district_names: dict = {}
    district_cities: dict = {}
    for r in conn.execute(
        """
        SELECT s.nces_school_id, s.name, s.district_name, s.nces_lea_id, s.state, s.city,
               s.grade_low, s.grade_high, sy.enrollment,
               sc.safety_score, sc.transparency_grade, sc.scoreable, sc.flags
        FROM schools s
        LEFT JOIN school_years sy
          ON sy.nces_school_id = s.nces_school_id AND sy.school_year = ?
        LEFT JOIN scores sc
          ON sc.nces_school_id = s.nces_school_id AND sc.school_year = ?
        """,
        (year, year),
    ):
        key = (r["state"], r["nces_lea_id"])
        by_district.setdefault(key, []).append(dict(r))
        district_names.setdefault(key, r["district_name"] or r["nces_lea_id"])
        if r["city"]:
            district_cities.setdefault(key, set()).add(r["city"].strip().upper())

    districts_written = 0
    for (st, lea), rows in by_district.items():
        slug = _district_slug_for(st, lea)
        if not slug:
            continue
        rows.sort(key=lambda s: (not s["scoreable"], -(s["safety_score"] or 0), s["name"] or ""))
        cities_in = sorted(
            (key, _SLUGS[(st, key)]) for key in district_cities.get((st, lea), set()) if (st, key) in _SLUGS
        )
        html_doc = render_district_page(
            st,
            lea,
            pretty_district(district_names[(st, lea)]),
            geo_district.get((st, lea)),
            rows,
            cities_in,
            year or "",
        )
        out_path = os.path.join(dist_dir, "districts", st.lower())
        os.makedirs(out_path, exist_ok=True)
        with open(os.path.join(out_path, f"{slug}.html"), "w", encoding="utf-8") as f:
            f.write(html_doc)
        districts_written += 1

    # ---- state pages ----
    # Editorial fragments are OPTIONAL and read from disk. A state without one
    # renders exactly as before, so publishing is per-state and reversible:
    # delete the file, regenerate, and the page is back to tables only.
    editorials = load_editorials()
    # True per-state school counts, so the page chip agrees with the editorial.
    school_counts = {
        r[0]: r[1]
        for r in conn.execute("SELECT state, COUNT(*) FROM schools WHERE state IS NOT NULL GROUP BY state")
    }

    # Ranked states drive the /states index (it's a leaderboard), but the set of
    # state PAGES comes from `state_page_keys` — every state with schools,
    # whether or not it has enough scoreable ones to rank. Sourcing pages from
    # geo_rankings gave 52 pages while the sitemap advertised 57, so AS, BI, GU,
    # MP and VI were submitted to Google and served a blank shell.
    ranked_states = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM geo_rankings WHERE level='state' AND school_year=? ORDER BY percentile_rank DESC",
            (geo_year,),
        )
    ]
    geo_state = {s["state"]: s for s in ranked_states}
    os.makedirs(os.path.join(dist_dir, "states"), exist_ok=True)
    states_written = 0
    for st in state_page_keys(conn):
        s = geo_state.get(st)  # None for unranked states; render_state_page handles it
        cities = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM geo_rankings WHERE level='city' AND state=? AND school_year=? "
                "AND rankable=1 ORDER BY percentile_rank DESC LIMIT 50",
                (st, geo_year),
            )
        ]
        districts = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM geo_rankings WHERE level='district' AND state=? AND school_year=? "
                "AND rankable=1 ORDER BY percentile_rank DESC LIMIT 25",
                (st, geo_year),
            )
        ]
        all_cities = sorted(
            (
                (key, pretty_city(geo_city[(s2, key)]["display_name"] if (s2, key) in geo_city else key))
                for (s2, key) in _SLUGS
                if s2 == st
            ),
            key=lambda t: t[1],
        )
        all_districts = sorted(
            (
                (pretty_district(district_names[(st, lea)]), _district_slug_for(st, lea))
                for (s2, lea) in by_district
                if s2 == st and _district_slug_for(st, lea)
            ),
            key=lambda t: t[0],
        )
        html_doc = render_state_page(
            st,
            s,
            cities,
            districts,
            all_cities,
            all_districts,
            geo_year or "",
            editorial=editorials.get(st, ""),
            total_schools=school_counts.get(st),
        )
        with open(os.path.join(dist_dir, "states", f"{st.lower()}.html"), "w", encoding="utf-8") as f:
            f.write(html_doc)
        states_written += 1

    with open(os.path.join(dist_dir, "states.html"), "w", encoding="utf-8") as f:
        f.write(render_states_index(ranked_states, geo_year or ""))

    with open(os.path.join(dist_dir, "methodology.html"), "w", encoding="utf-8") as f:
        f.write(render_methodology_page(peer_reference_table(conn)))

    # nginx's error_page target. Written here so it can never be missing while
    # the config references it.
    # ---- rankings pages ----
    # Replaces the SPA-only /rankings route. The React RankingsPage is deleted
    # in the same commit: nginx `try_files` serves rankings.html and the client
    # route would silently never render — the exact trap docs/ARCHITECTURE.md documents
    # for SchoolReportPage.jsx.
    ranked: dict = {}
    for lvl_key, lvl_db in (("cities", "city"), ("districts", "district"), ("states", "state")):
        ranked[lvl_key] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM geo_rankings WHERE level=? AND school_year=? AND rankable=1 "
                "ORDER BY percentile_rank DESC",
                (lvl_db, geo_year),
            )
        ]
    os.makedirs(os.path.join(dist_dir, "rankings"), exist_ok=True)
    rankings_written = 0
    with open(os.path.join(dist_dir, "rankings.html"), "w", encoding="utf-8") as f:
        f.write(render_rankings_index({k: len(v) for k, v in ranked.items()}, geo_year or ""))
    rankings_written += 1
    for lvl_key, rows in ranked.items():
        states_present = sorted({r["state"] for r in rows})
        with open(os.path.join(dist_dir, "rankings", f"{lvl_key}.html"), "w", encoding="utf-8") as f:
            f.write(render_rankings_page(lvl_key, None, rows[:250], geo_year or "", states_present))
        rankings_written += 1
        if lvl_key == "states":
            continue
        os.makedirs(os.path.join(dist_dir, "rankings", lvl_key), exist_ok=True)
        for st in state_page_keys(conn):
            in_state = [r for r in rows if r["state"] == st]
            with open(
                os.path.join(dist_dir, "rankings", lvl_key, f"{st.lower()}.html"), "w", encoding="utf-8"
            ) as f:
                f.write(render_rankings_page(lvl_key, st, in_state, geo_year or ""))
            rankings_written += 1

    for kind, counts in (
        (
            "districts",
            [
                (r[0], r[1])
                for r in conn.execute(
                    "SELECT state, COUNT(DISTINCT nces_lea_id) FROM schools "
                    "WHERE state IS NOT NULL GROUP BY state ORDER BY state"
                )
            ],
        ),
        (
            "cities",
            [
                (r[0], r[1])
                for r in conn.execute(
                    "SELECT state, COUNT(DISTINCT UPPER(TRIM(city))) FROM schools "
                    "WHERE city IS NOT NULL AND TRIM(city) != '' GROUP BY state ORDER BY state"
                )
            ],
        ),
    ):
        with open(os.path.join(dist_dir, f"{kind}.html"), "w", encoding="utf-8") as f:
            f.write(render_collection_index(kind, counts, geo_year or ""))

    from school_safety_db.web import queries as _q

    os.makedirs(os.path.join(dist_dir, "guide"), exist_ok=True)
    with open(os.path.join(dist_dir, "guide", "affordable-safe-schools.html"), "w", encoding="utf-8") as f:
        f.write(
            render_affordable_safe_guide(
                _q.get_affordable_safe(conn, geo_year, None, 25, 100), geo_year or ""
            )
        )

    with open(os.path.join(dist_dir, "limitations.html"), "w", encoding="utf-8") as f:
        f.write(render_limitations_page())

    with open(os.path.join(dist_dir, "404.html"), "w", encoding="utf-8") as f:
        f.write(render_404_page())

    # The homepage is the site's most important URL and was its weakest: a
    # 1.4KB shell with no body content at all. Must run after the state pages
    # so the links it emits already exist on disk.
    n_schools = conn.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    home_injected = inject_home_content(dist_dir, state_page_keys(conn), n_schools, year or "")

    return {
        "cities": cities_written,
        "districts": districts_written,
        "rankings": rankings_written,
        "states": states_written,
        "home_injected": home_injected,
    }


# ---------------------------------------------------------------- sitemap ----


def _sitemap_xml(urls: list[tuple[str, str]]) -> str:
    """`urls` is (loc, lastmod) pairs — lastmod varies by URL class, so it can
    no longer be one value stamped across the whole file."""
    entries = "".join(f"<url><loc>{_e(u)}</loc><lastmod>{lastmod}</lastmod></url>" for u, lastmod in urls)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{entries}</urlset>\n"
    )


def _lastmods(conn) -> dict[str, str]:
    """Real per-class `lastmod` values.

    Every URL used to carry `date.today()`, re-dated on every regeneration —
    which trains a crawler to ignore the field entirely, since the whole corpus
    claims to have changed every time we deploy. Per-school precision is
    available (`scores.computed_at` is per row) but meaningless: one batch job
    writes them all in the same second. Per-class is honest and cheap.
    """
    today = date.today().isoformat()

    def _max(sql: str) -> str:
        row = conn.execute(sql).fetchone()
        value = row[0] if row else None
        # computed_at is 'YYYY-MM-DD HH:MM:SS'; sitemaps want the date.
        return value[:10] if value else today

    return {
        "schools": _max("SELECT MAX(computed_at) FROM scores"),
        "geo": _max("SELECT MAX(computed_at) FROM geo_rankings"),
        # NOT date.today(). The hand-written pages (/methodology, /limitations,
        # /) do not change on a deploy that only regenerates data pages, and
        # re-dating them every run is the low-trust signal `lastmod` is
        # supposed to avoid — the exact thing the original `date.today()` for
        # ALL 120,900 URLs was doing. STATIC_CONTENT_CHANGED is bumped by hand
        # when that copy is actually edited.
        "static": STATIC_CONTENT_CHANGED,
    }


def generate_sitemap(conn, dist_dir: str) -> dict:
    """sitemap.xml (index) + sharded sitemap files + robots.txt. URL set is
    derived from the DB with the same logic the page generators use, so the
    sitemap and the actual generated pages can't drift apart."""
    slugs = city_slug_map(conn)
    lastmods = _lastmods(conn)

    # Only pages with content. Submitting the ~6.8K schools that have no scores
    # row at all asks Google to index a page whose only unique text is its
    # title — see pipeline/indexing.py.
    indexable = indexable_school_ids(conn)
    school_urls = [
        (f"{BASE_URL}/schools/{r[0]}", lastmods["schools"])
        for r in conn.execute("SELECT nces_school_id FROM schools ORDER BY nces_school_id")
        if r[0] in indexable
    ]
    city_urls = [
        (f"{BASE_URL}{city_url(st, slug)}", lastmods["geo"])
        for (st, _key), slug in sorted(slugs.items(), key=lambda kv: (kv[0][0], kv[1]))
    ]
    district_urls = [
        (f"{BASE_URL}{district_url(st, slug)}", lastmods["geo"])
        for (st, _lea), slug in sorted(district_slug_map(conn).items(), key=lambda kv: (kv[0][0], kv[1]))
    ]
    # Same source of truth as the page generator, or the two disagree and we
    # submit URLs that were never written (AS/BI/GU/MP/VI served blank pages).
    state_urls = [(f"{BASE_URL}{state_url(st)}", lastmods["geo"]) for st in state_page_keys(conn)]
    # /rankings and /guide/affordable-safe-schools are deliberately absent:
    # they are SPA-only, with no pre-rendered HTML, so submitting them asks
    # Google to index a 1.4KB empty shell. Re-add them when they get generated
    # pages of their own.
    static_urls = [
        (f"{BASE_URL}/", lastmods["static"]),
        (f"{BASE_URL}/methodology", lastmods["static"]),
        (f"{BASE_URL}/limitations", lastmods["static"]),
        # Back in the sitemap now that they are pre-rendered. PR-1 removed them
        # because they were SPA-only shells.
        (f"{BASE_URL}/rankings", lastmods["geo"]),
        (f"{BASE_URL}/districts", lastmods["geo"]),
        (f"{BASE_URL}/cities", lastmods["geo"]),
        # Back in the sitemap now that it is pre-rendered rather than an
        # SPA-only route serving the homepage's body.
        (f"{BASE_URL}/guide/affordable-safe-schools", lastmods["geo"]),
        *((f"{BASE_URL}/rankings/{lvl}", lastmods["geo"]) for lvl in ("cities", "districts", "states")),
        *(
            (f"{BASE_URL}/rankings/{lvl}/{st.lower()}", lastmods["geo"])
            for lvl in ("cities", "districts")
            for st in state_page_keys(conn)
        ),
        (f"{BASE_URL}/states", lastmods["geo"]),
    ]

    all_urls = static_urls + state_urls + city_urls + district_urls + school_urls
    shards = [all_urls[i : i + SHARD_SIZE] for i in range(0, len(all_urls), SHARD_SIZE)]

    lastmod = max(lastmods.values())
    shard_names = []
    for i, shard in enumerate(shards, 1):
        name = f"sitemap-{i}.xml"
        with open(os.path.join(dist_dir, name), "w", encoding="utf-8") as f:
            f.write(_sitemap_xml(shard))
        shard_names.append(name)

    index = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(
            f"<sitemap><loc>{BASE_URL}/{n}</loc><lastmod>{lastmod}</lastmod></sitemap>" for n in shard_names
        )
        + "</sitemapindex>\n"
    )
    with open(os.path.join(dist_dir, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(index)

    with open(os.path.join(dist_dir, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\n\nSitemap: {BASE_URL}/sitemap.xml\n")

    return {"urls": len(all_urls), "shards": len(shard_names)}
