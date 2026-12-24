# Operations

How production is built, deployed and kept healthy. Host-specific values are placeholders:

| Placeholder | Meaning |
|---|---|
| `<VPS_HOST>` | VPS hostname/IP (DNS for the domain resolves to it) |
| `<SSH_USER>` / `<SSH_KEY>` | Your SSH login to the VPS |
| `<DOMAIN>` | Public domain (production: `schoolsafetyindex.com`) |

## Topology

```
browser ──HTTPS──> nginx (<DOMAIN>)
                     ├── /api/*  ──proxy──> uvicorn/FastAPI on 127.0.0.1:8001 ──> SQLite (/opt/school-safety-db/data)
                     └── /*      ──files──> /opt/school-safety-db/frontend/dist
                                            (SPA shell + ~140k pre-rendered HTML pages)
```

## Environment: development happens on the VPS (since 2026-08-02)

The VPS hosts both a dev copy and prod. Any laptop is only an SSH client:
`ssh -i <SSH_KEY> <SSH_USER>@<VPS_HOST>`.

- **Dev copy**: `/opt/school-safety-db-dev`, a git clone of this repo that
  pushes through a GitHub deploy key with write access
- **Dev python**: `.venv/` inside the dev copy (Python 3.12, created from the
  conda interpreter, `pip install -e ".[dev]"`). Never `pip install -e` the
  dev tree into the prod conda env `school-safety-db` — that would flip the
  live service to importing dev code.
- **Dev DB**: `data/school_safety.db` inside the dev copy (sqlite `.backup`
  of prod; can be rebuilt from scratch from `/opt/data-raw` CSVs to exercise
  the loaders)
- **Prod**: `/opt/school-safety-db` — conda env `school-safety-db`, systemd
  unit, nginx. Only `scripts/deploy.sh` should write here.
- **Deploy**: `bash scripts/deploy.sh` (run as root from anywhere) — tests →
  vite build → sync code+SPA to prod → **restart API + health checks** →
  regenerate all static pages against prod DB. ~2-8 min end-to-end, site stays
  up. A successful run ends with `Deploy complete.` — **treat its absence as a
  failed deploy**, and don't judge it by exit code if you piped the script
  through `tee` (the pipeline reports `tee`'s status, not the script's).
- **Restart comes before page regeneration, deliberately** (reordered
  2026-08-11). The sync step puts the new SPA bundle live the moment it lands —
  nginx serves it off disk, no restart involved — while the API keeps running
  old code until the restart. With the ~7-minute regeneration in between, that
  mismatch stayed open the whole time, and a deploy killed during it stranded
  prod there: the new frontend called an endpoint the old API didn't have and
  got nginx's SPA HTML fallback instead of JSON. Page generation doesn't touch
  the API process, so it belongs last, where an interrupted run is harmless
  (pages are overwritten in place with content already being served).
- **A 200 from an `/api/` path is not proof the route exists** — unknown paths
  fall through to the SPA fallback and return HTML with a 200. When checking a
  new endpoint, assert the content type or parse the body; deploy.sh now
  asserts `application/json` on `/api/schools/search/map` for exactly this
  reason.
- **Health checks must not pipe `curl` into `grep -q`** (fixed 2026-08-11).
  `grep -q` exits on first match, SIGPIPEs `curl` mid-write (exit 23), and
  `set -o pipefail` then aborts the script — so a completely successful deploy
  reported failure, nondeterministically (4 runs in 5). Capture into a variable
  first, then `grep -q <<<"$var"`, so each command's status is judged alone.
- **Node**: v18 via apt on the VPS (vite 5.4 supports it). Peak build RSS
  ~333 MB — fine on this 1.9 GB box.
- **Push after every session**: `git push` — GitHub is the offsite copy; the
  VPS is otherwise the only machine with this code.

## VPS deployment

**Live at https://schoolsafetyindex.com** (and `www.`).

The VPS is shared with other sites. Server-wide conventions (port registry,
isolation model, site scaffolding and audit scripts) are documented on the
host itself, outside any project directory, so no deploy can overwrite them.
This project gets port 8001, its own `/opt` directory, conda env, systemd
unit and nginx server block.

**Runs as system user `schoolsafety`** (changed 2026-08-02 — it previously ran
as `www-data`, the same user as nginx, which meant an nginx compromise could
write this app's database). The systemd unit is sandboxed: `ProtectSystem=strict`
with `ReadWritePaths=/opt/school-safety-db/data`, so `data/` is the only
writable path.

Permissions that matter here:
- `frontend/dist` **must stay world-readable** (`755` dirs / `644` files) —
  nginx serves those 102k pre-rendered pages off disk as `www-data`. Tightening
  that tree 403s the public site.
- `.env` is `600` and `data/*.db` is `640`, both owned by `schoolsafety`.
  nginx never opens them.

nginx routing: `/etc/nginx/sites-available/00-default` is the server-wide
catch-all and rejects unknown Host headers and bare-IP requests on both :80 and
:443 — this project's block matches only its two exact hostnames. (Before
2026-08-02 there was no `default_server` on 443, so `https://<VPS_HOST>` and
any unknown-Host HTTPS request served *this* site by fallthrough.)

TLS via certbot, which auto-renews through `certbot.timer` (verified: renewed
2026-11-17, see #3).
Domain registered/DNS hosted at Cloudflare, DNS-only mode (not proxied) so
certbot's HTTP-01 challenge reaches the origin directly.

## nginx: two rules that broke the site when changed

Both learned the hard way on 2026-08-12; the deploy now asserts against both.

**`location = /` must be explicit.** `try_files $uri $uri.html @spa` has no
directory-index step, so "/" matches nothing, falls through to `@spa`, fails its
allowlist, and **serves the 404 page with a 404 status.** The homepage was down
until an explicit `location = / { try_files /index.html =404; }` was added. Every
pre-existing health check passed throughout — they asserted that junk 404s, never
that real pages 200.

**Do NOT put `$uri/` back in `try_files`.** It matched the generated directories
(`districts/`, `cities/`, `schools/`), so `/districts` 301'd to `/districts/` and
then **403'd** because autoindex is off. The fix for a bare collection path is a
generated index page (`districts.html`, `cities.html`), not a directory match.

Those two interact: the obvious fix for each is the other's bug. Keep the
explicit root location and no `$uri/`.

**When a route becomes pre-rendered, take it out of the `@spa` allowlist** —
`rankings` and `guide` both did. Only `/schools/{id}` still legitimately falls
back. A pre-rendered route left in the list means an unknown child path serves
the shell, which since the homepage injection means it serves the **homepage's
body** — how `/guide/affordable-safe-schools` came to dead-end on the homepage.

## Publishing editorials: two traps

`seo_pages.load_editorials()` reads `data/editorial_published/`, deliberately
separate from the drafts directory so page generation can never pick up
unreviewed model output. Publishing is per-state and reversible — delete a file,
regenerate, and that page is back to tables only.

**`EDITORIAL_DIR` is CWD-relative and generation runs in PROD.** The first
publish silently regenerated all 57 state pages *without* their editorials
because the promoted directory only existed in the dev tree. `deploy.sh` now
rsyncs `data/editorial_published/` (and only that — never the drafts).

**Publishing surfaced a contradiction on 52 of 57 state pages.** The chip read
"732 SCHOOLS" while the editorial prose said 769: `geo_rankings.n_schools`
counts schools with a scores row, not every public school in the state. Same
root confusion as the Clark County scored-set error, but visible as two numbers
disagreeing on one page. `render_state_page` now takes the true count. If you
add a number to a state page, check which basis it uses.

## Verification

```bash
curl -sI https://<DOMAIN>/
curl -s  https://<DOMAIN>/api/stats
curl -s  https://<DOMAIN>/schools/<nces_id> | grep '<title>'   # real school name = static page served
ssh -i <SSH_KEY> <SSH_USER>@<VPS_HOST> "systemctl status school-safety-db"
ssh -i <SSH_KEY> <SSH_USER>@<VPS_HOST> "journalctl -u school-safety-db -n 50"
ssh -i <SSH_KEY> <SSH_USER>@<VPS_HOST> "nginx -t"
ssh -i <SSH_KEY> <SSH_USER>@<VPS_HOST> "certbot renew --dry-run"
```

## Deployment history

- **2026-07-19:** first deploy from CCD 2021-22 + CRDC 2021-22: 102,067
  schools, 87,891 scoreable under v0.2.0, 1,619,318 incident rows (322 MB DB).
  The domain and TLS went live the same day.
- **2026-07-19:** rankings and the affordable-safe guide (Zillow ZHVI: 21,380
  cities, a 92.7% match). One real outage: a freshly synced DB was owned by
  the wrong uid, and the service crash-looped with "attempt to write a
  readonly database". Every deploy now fixes ownership.
- **2026-07-22:** the interactive map, using NCES geocodes for 98.2% of
  schools.
- **2026-08-02:** SEO surface (city/state/methodology pages, sharded sitemap).
  The service moved to a dedicated system user, a server-wide default nginx
  block was added, and development moved onto the VPS with `scripts/deploy.sh`.
- **2026-08-11/12:** search fixes, METHOD_VERSION 1.0.0, the district and
  rankings tiers, first migrations in deploy, real 404s, and published state
  editorials.
- **2026-11-17:** the TLS certificate auto-renewed (#3).
- **2026-12-23:** METHOD_VERSION 1.1.0 (K-6 and K-8 peer groups). Scores,
  rankings, 52 of the 57 state editorials and all pages shipped together, so
  the prose never disagreed with the numbers for longer than one deploy.
