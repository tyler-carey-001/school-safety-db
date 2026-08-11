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
type, zero required JS, no new dependencies. Trust rules from CLAUDE.md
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
    pretty_city,
    score_chip,
    state_name,
    state_url,
)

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
  body {{ margin:0; background:{COLORS['paper']}; font-family:'Public Sans',-apple-system,'Segoe UI',sans-serif; color:{COLORS['ink']}; }}
  a {{ color:{COLORS['ink']}; }}
  nav a {{ text-decoration:none; font-size:13.5px; font-weight:600; margin-right:20px; }}
  h1 {{ font-family:'Zilla Slab',Georgia,serif; font-size:32px; font-weight:700; margin:0 0 6px; line-height:1.15; }}
  h2 {{ font-family:'Zilla Slab',Georgia,serif; font-size:20px; font-weight:600; margin:0 0 12px; }}
  section {{ background:{COLORS['card']}; border:1px solid {COLORS['line']}; border-radius:10px; padding:20px 22px; margin-bottom:14px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th {{ text-align:left; color:{COLORS['mutedSolid']}; font-size:11.5px; letter-spacing:0.08em; padding:0 6px 6px; }}
  td {{ padding:8px 6px; border-top:1px solid {COLORS['line']}; }}
  .crumbs {{ font-size:13px; color:{COLORS['mutedSolid']}; margin-bottom:14px; }}
  .crumbs a {{ color:{COLORS['mutedSolid']}; }}
  .chips {{ display:flex; gap:10px; flex-wrap:wrap; margin:14px 0 18px; }}
  .chip {{ background:{COLORS['card']}; border:1px solid {COLORS['line']}; border-radius:8px; padding:10px 14px; }}
  .chip b {{ display:block; font-family:'Zilla Slab',Georgia,serif; font-size:22px; font-weight:700; line-height:1.1; }}
  .chip span {{ font-size:11px; letter-spacing:0.1em; font-weight:700; color:{COLORS['mutedSolid']}; }}
  .note {{ background:#EEF1EF; border:1px dashed {COLORS['gray']}; border-radius:10px; padding:14px 18px; margin-bottom:14px; font-size:13.5px; }}
  @media print {{ nav {{ display:none; }} body {{ background:#fff; }} }}
</style>
</head>
<body>
<nav style="border-bottom:1px solid {COLORS['line']};background:{COLORS['card']};padding:14px 16px;text-align:center;">
  <a href="/">Search</a><a href="/rankings">Rankings</a><a href="/guide/affordable-safe-schools">Affordable &amp; Safe Guide</a><a href="/methodology">How It Works</a>
</nav>
<div style="max-width:860px;margin:0 auto;padding:26px 16px 60px;">
{body}
  <footer style="font-size:12.5px;color:{COLORS['mutedSolid']};line-height:1.6;padding:6px 4px;">
    <strong style="color:{COLORS['ink']};"><a href="/methodology">How we score</a>.</strong> Scores weight serious,
    hard-to-hide incidents most heavily, normalize per 1,000 students, and never grade a suspected non-reporter as
    "safe." Sources: U.S. Dept. of Education Civil Rights Data Collection, NCES Common Core of Data, Zillow Home
    Value Index. Data reflects what schools reported and may undercount actual incidents. Not a prediction of
    future safety — pair it with your own visits and judgment.
  </footer>
</div>
</body>
</html>
"""


def _money(v) -> str:
    return f"${v:,.0f}" if v is not None else "—"


def _school_table(rows: list, show_district: bool = False) -> str:
    """Shared school-list table. rows need: nces_school_id, name, grade_low,
    grade_high, enrollment, safety_score, transparency_grade, scoreable
    (+ district_name when show_district)."""
    trs = []
    for s in rows:
        grades = f"{_e(s['grade_low'])}–{_e(s['grade_high'])}" if s["grade_low"] and s["grade_high"] else ""
        district_td = f'<td style="color:{COLORS["mutedSolid"]};font-size:12.5px;">{_e(s["district_name"] or "")}</td>' if show_district else ""
        enroll = f"{s['enrollment']:,}" if s["enrollment"] else ""
        score_cell = score_chip(s["safety_score"], s["scoreable"])
        if not s["scoreable"] or s["safety_score"] is None:
            score_cell += f' <span style="font-size:11px;color:{COLORS["mutedSolid"]};">insufficient data</span>'
        trs.append(
            f'<tr><td><a href="/schools/{_e(s["nces_school_id"])}" style="font-weight:600;text-decoration:none;">{_e(s["name"])}</a></td>'
            f"{district_td}"
            f'<td style="color:{COLORS["mutedSolid"]};font-size:12.5px;">{grades}</td>'
            f'<td style="text-align:right;color:{COLORS["mutedSolid"]};font-size:12.5px;">{enroll}</td>'
            f'<td style="text-align:right;white-space:nowrap;">{score_cell}</td>'
            f'<td style="text-align:right;font-weight:600;">{_e(s["transparency_grade"] or "")}</td></tr>'
        )
    district_th = "<th>DISTRICT</th>" if show_district else ""
    return (
        f"<table><thead><tr><th>SCHOOL</th>{district_th}<th>GRADES</th>"
        '<th style="text-align:right;">STUDENTS</th><th style="text-align:right;">SAFETY SCORE</th>'
        '<th style="text-align:right;">GRADE</th></tr></thead>'
        f"<tbody>{''.join(trs)}</tbody></table>"
    )


# ------------------------------------------------------------ city pages ----

def render_city_page(state: str, city_key: str, display: str, geo: dict | None, schools: list, year: str) -> str:
    st_full = state_name(state)
    loc = f"{display}, {state}"
    n_schools = len(schools)
    n_scoreable = sum(1 for s in schools if s["scoreable"])

    chips = [
        f'<div class="chip"><b>{n_schools}</b><span>SCHOOLS</span></div>',
        f'<div class="chip"><b>{n_scoreable}</b><span>WITH TRUSTED DATA</span></div>',
    ]
    rank_note = ""
    desc_extra = ""
    if geo and geo["rankable"]:
        pct = round(geo["percentile_rank"])
        chips.append(
            f'<div class="chip"><b>{pct}</b><span>CITY SAFETY PERCENTILE</span></div>'
        )
        desc_extra = f" {display} ranks safer than {pct}% of ranked U.S. cities."
    else:
        rank_note = (
            f'<div class="note"><strong>Why no city ranking?</strong> Only {n_scoreable} of '
            f"{n_schools} schools here have trustworthy data — we rank a city only when at "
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
            f' (Zillow ZHVI, {_e(geo["zhvi_month"] or "latest")})'
            + (
                f' — cheaper than {round(geo["affordability_percentile"])}% of ZHVI-matched cities.'
                if geo["affordability_percentile"] is not None else "."
            )
            + f' Comparing safety against price? See the <a href="/guide/affordable-safe-schools">Affordable &amp; Safe guide</a>.</p>'
        )

    body = f"""
  <div class="crumbs"><a href="/states">All states</a> › <a href="{state_url(state)}">{_e(st_full)}</a> › {_e(display)}</div>
  <h1>Schools in {_e(display)}, {_e(state)}</h1>
  <p style="font-size:14px;color:{COLORS['mutedSolid']};margin:0;">Safety scores and transparency grades from federal
  incident data · {_e(year)} collection</p>
  <div class="chips">{''.join(chips)}</div>
  {rank_note}
  {zhvi_line}
  <section>
    <h2>All schools, safest first</h2>
    {_school_table(schools, show_district=True)}
  </section>
"""
    # City and state pages carried no structured data at all despite rendering
    # a breadcrumb trail and a ranked table — both are annotatable as-is.
    path = city_url(state, _slug_for(state, city_key))
    extra_head = _ld_script({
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
    }) + "\n" + _ld_script({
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
    }) + "\n" + _ld_script(breadcrumb_ld([
        ("Home", f"{BASE_URL}/"),
        (state_name(state), f"{BASE_URL}{state_url(state)}"),
        (f"{display}, {state}", f"{BASE_URL}{path}"),
    ]))
    return _page(title, description, path, body, extra_head=extra_head)


# _slug_for is set per-run by generate_geo_pages (the slug map is computed
# once and shared with the school-page generator) — module-level so
# render_city_page doesn't need it threaded through every call.
_SLUGS: dict = {}


def _slug_for(state: str, city_key: str) -> str:
    return _SLUGS.get((state, city_key), "")


# ----------------------------------------------------------- state pages ----

def render_state_page(state: str, geo: dict | None, cities: list, districts: list, all_cities: list, year: str) -> str:
    st_full = state_name(state)
    n_schools = geo["n_schools"] if geo else sum(c["n_schools"] for c in cities)
    n_scoreable = geo["n_scoreable"] if geo else 0

    title = f"{st_full} School Safety Rankings by City & District | {SITE_NAME}"
    description = (
        f"Which {st_full} cities and school districts have the safest schools? Rankings built "
        f"from federal incident data across {n_schools:,} schools, with typical home values for "
        f"each ranked city."
    )

    def city_rows(rows):
        out = []
        for i, c in enumerate(rows, 1):
            afford = (
                f'{_money(c["zhvi_latest"])}' if c["zhvi_latest"] is not None else "—"
            )
            out.append(
                f'<tr><td style="color:{COLORS["mutedSolid"]};">{i}</td>'
                f'<td><a href="{city_url(state, _slug_for(state, c["geo_key"]))}" style="font-weight:600;text-decoration:none;">{_e(pretty_city(c["display_name"]))}</a></td>'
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
                f'<td style="font-weight:600;">{_e(d["display_name"])}</td>'
                f'<td style="text-align:right;">{round(d["percentile_rank"])}</td>'
                f'<td style="text-align:right;color:{COLORS["mutedSolid"]};">{d["n_scoreable"]} of {d["n_schools"]}</td></tr>'
            )
        return "".join(out)

    az = "".join(
        f'<a href="{city_url(state, _slug_for(state, k))}" style="font-size:13px;text-decoration:none;'
        f'display:inline-block;margin:0 14px 8px 0;">{_e(d)}</a>'
        for k, d in all_cities
    )

    ranked_cities_section = ""
    if cities:
        ranked_cities_section = f"""
  <section>
    <h2>Safest ranked cities in {_e(st_full)}</h2>
    <p style="font-size:12.5px;color:{COLORS['mutedSolid']};margin:0 0 10px;">Percentile is against all ranked U.S.
    cities (higher = safer). Only cities with ≥5 trustworthy-data schools are ranked. Home value is Zillow's ZHVI.</p>
    <table><thead><tr><th>#</th><th>CITY</th><th style="text-align:right;">SAFETY PCTL</th>
    <th style="text-align:right;">SCHOOLS</th><th style="text-align:right;">HOME VALUE</th></tr></thead>
    <tbody>{city_rows(cities)}</tbody></table>
  </section>"""

    districts_section = ""
    if districts:
        districts_section = f"""
  <section>
    <h2>Safest ranked districts</h2>
    <table><thead><tr><th>#</th><th>DISTRICT</th><th style="text-align:right;">SAFETY PCTL</th>
    <th style="text-align:right;">SCHOOLS</th></tr></thead>
    <tbody>{district_rows(districts)}</tbody></table>
  </section>"""

    body = f"""
  <div class="crumbs"><a href="/states">All states</a> › {_e(st_full)}</div>
  <h1>{_e(st_full)} school safety</h1>
  <p style="font-size:14px;color:{COLORS['mutedSolid']};margin:0;">City and district rankings from federal incident
  data · {_e(year)} collection</p>
  <div class="chips">
    <div class="chip"><b>{n_schools:,}</b><span>SCHOOLS</span></div>
    <div class="chip"><b>{n_scoreable:,}</b><span>WITH TRUSTED DATA</span></div>
    <div class="chip"><b>{len(cities)}</b><span>RANKED CITIES</span></div>
  </div>
  {ranked_cities_section}
  {districts_section}
  <section>
    <h2>Every {_e(st_full)} city with schools</h2>
    <div>{az}</div>
  </section>
"""
    extra_head = _ld_script({
        "@context": "https://schema.org",
        "@type": "Place",
        "name": st_full,
        "url": f"{BASE_URL}{state_url(state)}",
        "address": {
            "@type": "PostalAddress",
            "addressRegion": state,
            "addressCountry": "US",
        },
    }) + "\n" + _ld_script({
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
    }) + "\n" + _ld_script(breadcrumb_ld([
        ("Home", f"{BASE_URL}/"),
        (st_full, f"{BASE_URL}{state_url(state)}"),
    ]))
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
        f'<td style="text-align:right;">{round(s["percentile_rank"]) if s["percentile_rank"] is not None else "—"}</td>'
        f'<td style="text-align:right;color:{COLORS["mutedSolid"]};">{s["n_scoreable"]:,} of {s["n_schools"]:,}</td></tr>'
        for i, s in enumerate(states, 1)
    )
    body = f"""
  <h1>School safety by state</h1>
  <p style="font-size:14px;color:{COLORS['mutedSolid']};margin:0 0 14px;">Safest first — percentile against other
  states, from federally reported serious-incident rates · {_e(year)} collection</p>
  <section>
    <table><thead><tr><th>#</th><th>STATE</th><th style="text-align:right;">SAFETY PCTL</th>
    <th style="text-align:right;">SCHOOLS WITH TRUSTED DATA</th></tr></thead><tbody>{trs}</tbody></table>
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
        "Why does a school show 'insufficient data' instead of a score?",
        "Usually because it reported implausibly little compared to similar schools. We never "
        "grade a suspected non-reporter as safe — hiding incidents should not earn a better "
        "score than honestly reporting them.",
    ),
    (
        "What is the transparency grade?",
        "A separate A–F measure of how completely a school reported, independent of how many "
        "incidents it had. A school can have many reported incidents and an A for transparency — "
        "that data is more trustworthy than a suspicious row of zeros.",
    ),
    (
        "Can I use this to pick a home or advise clients?",
        "It's built for exactly that research — comparing schools, cities, and districts on the "
        "same footing, with home values alongside. But it reflects what schools reported in a "
        "federal collection year, not everything that happened. Treat it as one strong input "
        "next to school visits, local knowledge, and your own judgment — not a verdict.",
    ),
]


def render_methodology_page() -> str:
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
      <li><strong>Protect small schools from bad luck.</strong> Rates are statistically shrunk toward the district
      average, so one incident at a 90-student school doesn't brand it dangerous.</li>
      <li><strong>Rank nationally.</strong> The final score is a percentile against every scored U.S. school —
      higher is safer.</li>
    </ol>
  </section>

  <section>
    <h2>The transparency grade — why we refuse to score some schools</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;">The most dangerous number in school data is a fake
    zero. A large school reporting zero incidents in every category, in a district where peers report plenty, is
    far more likely hiding problems than free of them. Those schools get a failing transparency grade and
    <em>no safety score at all</em> — flagged as suspected non-reporters instead of rewarded as "safe." Reporting
    completeness (A–F) is always shown next to the score so you know how much to trust it.</p>
  </section>

  <section>
    <h2>City and state rankings</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 8px;">City, district, and state pages aggregate the raw
    serious-incident rates of their schools (never averaging percentiles, which is statistically invalid) and rank
    each geography against its own peers. A city is only ranked when at least 5 of its schools have trustworthy
    data — we show "why no ranking" honestly instead of ranking on thin evidence. City pages also show Zillow's
    typical home value, so safety can be weighed against price — see the
    <a href="/guide/affordable-safe-schools">Affordable &amp; Safe guide</a>.</p>
  </section>

  <section>
    <h2>Honest limitations</h2>
    <ul style="font-size:14px;line-height:1.7;padding-left:20px;margin:0;">
      <li>Scores reflect <strong>reported</strong> incidents in a federal collection year. Real incidents are
      undercounted everywhere; that's exactly why the transparency grade exists.</li>
      <li>The current data covers one collection year — trends will appear as more years are loaded.</li>
      <li>Fully-virtual schools can be flagged as non-reporters even though having no campus genuinely means no
      campus incidents — check the school type before reading an "insufficient data" flag as suspicious.</li>
      <li>This is <strong>not a prediction</strong> of what will happen to any student, and not a substitute for
      visiting a school or talking to its community.</li>
    </ul>
  </section>

  {faq_html}
"""
    return _page(title, description, "/methodology", body, extra_head=extra_head)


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
            if text[after:after + 1] == "\n":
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
<div style="max-width:780px;margin:0 auto;padding:26px 16px 60px;font-family:'Public Sans',-apple-system,'Segoe UI',sans-serif;color:{COLORS['ink']};">
  <h1 style="font-family:'Zilla Slab',Georgia,serif;font-size:34px;font-weight:700;margin:0 0 14px;">
    School safety scores for every US public school</h1>
  <p style="font-size:16px;line-height:1.6;max-width:65ch;color:{COLORS['mutedSolid']};">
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
        shell = shell[:start] + shell[end + len(HOME_MARKER_END):]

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
    ld = HOME_HEAD_START + "\n" + _ld_script({
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": SITE_NAME,
        "url": f"{BASE_URL}/",
        "potentialAction": {
            "@type": "SearchAction",
            "target": {"@type": "EntryPoint", "urlTemplate": f"{BASE_URL}/?q={{search_term_string}}"},
            "query-input": "required name=search_term_string",
        },
    }) + "\n" + _ld_script({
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
    }) + "\n" + HOME_HEAD_END
    shell = _replace_marked(shell, HOME_HEAD_START, HOME_HEAD_END, ld, "</head>")

    with open(path, "w", encoding="utf-8") as f:
        f.write(shell)
    return True


# ------------------------------------------------------------- generation ----

def generate_geo_pages(conn, dist_dir: str) -> dict:
    """Write cities/{st}/{slug}.html, states/{st}.html, states.html and
    methodology.html into the built frontend dist dir. nginx's
    `try_files $uri $uri.html` serves them at the extensionless URLs."""
    global _SLUGS
    _SLUGS = city_slug_map(conn)

    year = conn.execute("SELECT MAX(school_year) FROM scores").fetchone()[0]
    geo_year_row = conn.execute("SELECT MAX(school_year) FROM geo_rankings").fetchone()
    geo_year = geo_year_row[0] if geo_year_row else year

    geo_city = {
        (g["state"], g["geo_key"]): dict(g)
        for g in conn.execute(
            "SELECT * FROM geo_rankings WHERE level='city' AND school_year=?", (geo_year,)
        )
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

    # ---- state pages ----
    # Ranked states drive the /states index (it's a leaderboard), but the set of
    # state PAGES comes from `state_page_keys` — every state with schools,
    # whether or not it has enough scoreable ones to rank. Sourcing pages from
    # geo_rankings gave 52 pages while the sitemap advertised 57, so AS, BI, GU,
    # MP and VI were submitted to Google and served a blank shell.
    ranked_states = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM geo_rankings WHERE level='state' AND school_year=? "
            "ORDER BY percentile_rank DESC",
            (geo_year,),
        )
    ]
    geo_state = {s["state"]: s for s in ranked_states}
    os.makedirs(os.path.join(dist_dir, "states"), exist_ok=True)
    states_written = 0
    for st in state_page_keys(conn):
        s = geo_state.get(st)   # None for unranked states; render_state_page handles it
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
        html_doc = render_state_page(st, s, cities, districts, all_cities, geo_year or "")
        with open(os.path.join(dist_dir, "states", f"{st.lower()}.html"), "w", encoding="utf-8") as f:
            f.write(html_doc)
        states_written += 1

    with open(os.path.join(dist_dir, "states.html"), "w", encoding="utf-8") as f:
        f.write(render_states_index(ranked_states, geo_year or ""))

    with open(os.path.join(dist_dir, "methodology.html"), "w", encoding="utf-8") as f:
        f.write(render_methodology_page())

    # nginx's error_page target. Written here so it can never be missing while
    # the config references it.
    with open(os.path.join(dist_dir, "404.html"), "w", encoding="utf-8") as f:
        f.write(render_404_page())

    # The homepage is the site's most important URL and was its weakest: a
    # 1.4KB shell with no body content at all. Must run after the state pages
    # so the links it emits already exist on disk.
    n_schools = conn.execute("SELECT COUNT(*) FROM schools").fetchone()[0]
    home_injected = inject_home_content(dist_dir, state_page_keys(conn), n_schools, year or "")

    return {
        "cities": cities_written,
        "states": states_written,
        "home_injected": home_injected,
    }


# ---------------------------------------------------------------- sitemap ----

def _sitemap_xml(urls: list[tuple[str, str]]) -> str:
    """`urls` is (loc, lastmod) pairs — lastmod varies by URL class, so it can
    no longer be one value stamped across the whole file."""
    entries = "".join(
        f"<url><loc>{_e(u)}</loc><lastmod>{lastmod}</lastmod></url>" for u, lastmod in urls
    )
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
        "static": today,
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
    # Same source of truth as the page generator, or the two disagree and we
    # submit URLs that were never written (AS/BI/GU/MP/VI served blank pages).
    state_urls = [
        (f"{BASE_URL}{state_url(st)}", lastmods["geo"]) for st in state_page_keys(conn)
    ]
    # /rankings and /guide/affordable-safe-schools are deliberately absent:
    # they are SPA-only, with no pre-rendered HTML, so submitting them asks
    # Google to index a 1.4KB empty shell. Re-add them when they get generated
    # pages of their own.
    static_urls = [
        (f"{BASE_URL}/", lastmods["static"]),
        (f"{BASE_URL}/methodology", lastmods["static"]),
        (f"{BASE_URL}/states", lastmods["geo"]),
    ]

    all_urls = static_urls + state_urls + city_urls + school_urls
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
            f"<sitemap><loc>{BASE_URL}/{n}</loc><lastmod>{lastmod}</lastmod></sitemap>"
            for n in shard_names
        )
        + "</sitemapindex>\n"
    )
    with open(os.path.join(dist_dir, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(index)

    with open(os.path.join(dist_dir, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\n\nSitemap: {BASE_URL}/sitemap.xml\n")

    return {"urls": len(all_urls), "shards": len(shard_names)}
