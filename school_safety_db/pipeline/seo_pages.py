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

from school_safety_db.pipeline.static_pages import (
    BASE_URL,
    COLORS,
    SITE_NAME,
    _e,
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
    return _page(title, description, city_url(state, _slug_for(state, city_key)), body)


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
    return _page(title, description, state_url(state), body)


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
    states = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM geo_rankings WHERE level='state' AND school_year=? "
            "ORDER BY percentile_rank DESC",
            (geo_year,),
        )
    ]
    os.makedirs(os.path.join(dist_dir, "states"), exist_ok=True)
    states_written = 0
    for s in states:
        st = s["state"]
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
        f.write(render_states_index(states, geo_year or ""))

    with open(os.path.join(dist_dir, "methodology.html"), "w", encoding="utf-8") as f:
        f.write(render_methodology_page())

    # nginx's error_page target. Written here so it can never be missing while
    # the config references it.
    with open(os.path.join(dist_dir, "404.html"), "w", encoding="utf-8") as f:
        f.write(render_404_page())

    return {"cities": cities_written, "states": states_written}


# ---------------------------------------------------------------- sitemap ----

def _sitemap_xml(urls: list[str], lastmod: str) -> str:
    entries = "".join(
        f"<url><loc>{_e(u)}</loc><lastmod>{lastmod}</lastmod></url>" for u in urls
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{entries}</urlset>\n"
    )


def generate_sitemap(conn, dist_dir: str) -> dict:
    """sitemap.xml (index) + sharded sitemap files + robots.txt. URL set is
    derived from the DB with the same logic the page generators use, so the
    sitemap and the actual generated pages can't drift apart."""
    slugs = city_slug_map(conn)
    lastmod = date.today().isoformat()

    school_urls = [
        f"{BASE_URL}/schools/{r[0]}"
        for r in conn.execute("SELECT nces_school_id FROM schools ORDER BY nces_school_id")
    ]
    city_urls = [
        f"{BASE_URL}{city_url(st, slug)}" for (st, _key), slug in sorted(slugs.items(), key=lambda kv: (kv[0][0], kv[1]))
    ]
    state_urls = [
        f"{BASE_URL}{state_url(r[0])}"
        for r in conn.execute("SELECT DISTINCT state FROM schools ORDER BY state")
    ]
    static_urls = [
        f"{BASE_URL}/",
        f"{BASE_URL}/rankings",
        f"{BASE_URL}/guide/affordable-safe-schools",
        f"{BASE_URL}/methodology",
        f"{BASE_URL}/states",
    ]

    all_urls = static_urls + state_urls + city_urls + school_urls
    shards = [all_urls[i : i + SHARD_SIZE] for i in range(0, len(all_urls), SHARD_SIZE)]

    shard_names = []
    for i, shard in enumerate(shards, 1):
        name = f"sitemap-{i}.xml"
        with open(os.path.join(dist_dir, name), "w", encoding="utf-8") as f:
            f.write(_sitemap_xml(shard, lastmod))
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
