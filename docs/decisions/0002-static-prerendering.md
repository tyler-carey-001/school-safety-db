# 0002: Pre-render every content page to static HTML

Status: Accepted (2026-07-19)

## Context

The frontend began as a client-rendered React single-page application (SPA).
A crawler or link-preview fetcher that does not run JavaScript received an
empty `<div id="root"></div>`: no school name, no score, no text.

The site exists so that a parent can find one specific school from a search
engine. That requires each school to have its own indexable page with real
content, which an SPA shell cannot provide.

## Decision

Generate a complete HTML file for every content page during the build, and
have nginx serve those files directly.

The pipeline writes about 140,000 pages: 102,067 school pages, 18,771 city
pages, 18,539 district pages, and a smaller set of state, rankings,
methodology, limitations and guide pages. School pages come from
`pipeline/static_pages.py`. Everything else comes from `pipeline/seo_pages.py`.

School pages are rendered from `queries.get_school_report()`, the same
function the JSON API calls. The templates are Python f-strings.

nginx resolves a request with `try_files $uri $uri.html @spa`. A request for
`/schools/{id}` finds `schools/{id}.html` and returns it. Only paths under
`/schools` may fall through to the SPA shell. Every other unknown path gets a
real 404.

The React app remains for the search page at `/` and for the school report
route. A visitor who clicks a search result is navigated client-side, so that
visitor sees the React school page, not the pre-rendered one.

## Consequences

Good:

- Every page is readable with JavaScript turned off. The only scripted
  feature on a school page is the embedded map, and a plain link to
  OpenStreetMap works without it.
- Pages are served from disk by nginx, with no application code involved.
- Each page has its own title, meta description and structured data.
- Unknown URLs return a 404 status instead of a 200 with an empty shell.

Bad:

- The school page has two renderers, a React component and a Python
  template, with no shared runtime. They can drift apart. This already
  happened once: a map was added to the React page only and was missing from
  directly loaded pages in production.
- The drift is controlled by a test, not removed. The test checks source
  text for a list of section headings, not rendered output, so wording
  inside a section can still differ.
- One divergence is known and declared: the Trend card exists only in React
  (issue [#6](https://github.com/tyler-carey-001/school-safety-db/issues/6)).
- Design tokens (colors) are copied by hand from
  `frontend/src/styles/tokens.js` into the Python templates.
- All pages are regenerated on each deploy, which takes several minutes.
  Pages are overwritten in place so the site stays up while this runs.
- When a route becomes pre-rendered, its React route and its nginx SPA
  allowlist entry must be removed in the same change.

## Alternatives considered

- **A server-rendering framework (for example Next.js).** It would give one
  renderer for both paths. It was rejected because it meant re-platforming
  the frontend and running a Node server, for data that changes only when the
  pipeline runs.

## Where to look

- `school_safety_db/pipeline/static_pages.py`, `pipeline/seo_pages.py`
- `frontend/src/pages/SchoolReportPage.jsx`, `frontend/src/App.jsx`
- `docker/nginx.conf` (routing rules, identical to production)
- `tests/unit/test_static_pages.py`: section parity, `KNOWN_DIVERGENCES`,
  the no-JavaScript check and HTML escaping
- `tests/unit/test_nginx_parity.py`
