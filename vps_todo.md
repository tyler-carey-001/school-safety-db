# VPS Deployment Checklist — School Safety DB

Deploys as a second site alongside OtherProject on the existing VPS, per the
multi-site convention in `<other-project>/CLAUDE.md`. No new VPS,
no new SSH key, no Vultr API needed.

## Live Deployment Details

- **VPS IP**: <VPS_HOST> (shared with other-site)
- **User**: root
- **App path**: /opt/school-safety-db
- **Conda env**: school-safety-db (Python 3.12) at /opt/miniconda3/envs/school-safety-db/
- **Port**: 8001 (other-site has 8000)
- **Automation SSH key**: ~/.ssh/vps_key (same key already used for other-site)
- **Site**: **LIVE** at https://schoolsafetyindex.com and https://www.schoolsafetyindex.com
- **Deployed**: 2026-07-19 — 102,067 schools / 87,891 scoreable / 1,619,318
  incident rows loaded from real CCD 2021-22 Directory + CRDC 2021-22 data
- **Domain live**: 2026-07-19 — schoolsafetyindex.com bought via Cloudflare
  registrar, DNS A records (`@` and `www`) added as DNS-only (grey cloud, not
  proxied — required so certbot's HTTP-01 challenge reaches the origin
  directly), TLS issued via certbot, HTTP→HTTPS redirect enabled

## One-time Setup — COMPLETED (2026-07-19)

- [x] Build frontend locally: `cd frontend && npm ci && npm run build`
- [x] rsync app code + `frontend/dist/` + `sql/` to `/opt/school-safety-db`
      (exclude `.env*`, `data/`, `frontend/node_modules/`, `frontend/src/`,
      `__pycache__/`, `.git/`, `*.egg-info/`)
- [x] `conda create -n school-safety-db python=3.12 -y && pip install -e .`
      inside `/opt/school-safety-db`
- [x] Write `/opt/school-safety-db/.env`:
      `APP_ENV=development`,
      `DATABASE_URL=sqlite:////opt/school-safety-db/data/school_safety.db`,
      `CORS_ORIGINS=*`
- [x] `python -m school_safety_db init` on the VPS
- [x] rsync the locally-populated `data/school_safety.db` to the VPS (322MB)
- [x] Install systemd unit (`deploy/school-safety-db.service`, filled in from
      `multi-site-app-template.service`: PROJECT_NAME=school-safety-db,
      PROJECT_PORT=8001, START_MODULE=school_safety_db);
      `systemctl daemon-reload && systemctl enable --now school-safety-db`
      — confirmed `active`/`enabled`, bound to 127.0.0.1:8001 only
- [x] Write custom nginx conf (`deploy/school-safety-db.nginx.conf` —
      **not** a template sed-fill; needs two location blocks since this
      project serves a static frontend build, not FastAPI-rendered HTML):
      `location /api/` proxies to 127.0.0.1:8001, `location /` serves
      `/opt/school-safety-db/frontend/dist` with SPA fallback
      — copied to `/etc/nginx/sites-available/school-safety-db` only,
      deliberately **not** symlinked into `sites-enabled/` (see Bare-IP note)
- [x] `nginx -t` confirmed the new conf doesn't break other-site's live
      config; other-site verified still `active`, `/login` still 200
- [ ] UFW: no change needed (80/443 already open globally)
- [ ] `chown -R www-data:www-data /opt/school-safety-db/data` — done

## Bare-IP routing — RESOLVED (domain now live, 2026-07-19)

OtherProject's nginx block still claims `<VPS_HOST>:80` as `server_name
<VPS_HOST> _;` (bare IP + catch-all) — that never changed and still works
(`/login` still returns 200). school-safety-db's block matches only
`schoolsafetyindex.com` / `www.schoolsafetyindex.com` by exact hostname, so
the two coexist without conflict; the bare IP still routes to
other-site exactly as before.

## Domain + TLS — COMPLETED (2026-07-19)

- [x] Bought schoolsafetyindex.com via Cloudflare registrar
- [x] Added DNS A records for `@` and `www` → <VPS_HOST>, proxy status
      **DNS only** (grey cloud) — required for certbot's HTTP-01 challenge
- [x] Updated `deploy/school-safety-db.nginx.conf` `server_name` to
      `schoolsafetyindex.com www.schoolsafetyindex.com`, symlinked into
      `sites-enabled/`, `nginx -t` passed
- [x] `certbot --nginx -d schoolsafetyindex.com -d www.schoolsafetyindex.com
      --redirect` — cert issued, expires 2026-10-17, auto-renews via
      certbot's systemd timer, HTTP→HTTPS redirect active
- [x] `.env` updated: `APP_ENV=production`,
      `CORS_ORIGINS=https://schoolsafetyindex.com,https://www.schoolsafetyindex.com`
- [x] `systemctl restart school-safety-db`
- [x] Verified: both domains return 200 over HTTPS, HTTP redirects (301) to
      HTTPS, API reachable, other-site unaffected

## Rankings + affordable-safe guide — COMPLETED (2026-07-19)

- [x] Downloaded real Zillow ZHVI city home-value data (21,380 cities,
      92.7% match rate against rankable cities), computed state/district/city
      safety rankings (52 states, 4,324/17,624 rankable districts,
      4,140/18,386 rankable cities at the default `--min-scoreable 5`)
- [x] Deployed via `scripts/sync_to_vps.sh`
- [x] **Gotcha hit and fixed**: after `sync_to_vps.sh` rsyncs a fresh
      `school_safety.db` (over an SSH session as root), the file lands on
      the VPS owned by the LOCAL machine's uid, not `www-data`. The service
      runs as `www-data` and calls `init_db()` on every startup — a
      root/other-uid-owned db file makes it crash-loop with "attempt to
      write a readonly database." `sync_to_vps.sh` now re-runs
      `chown -R www-data:www-data` after every DB sync, not just once at
      initial deploy — this was a real outage (briefly) caught and fixed
      during this deployment, not a pre-emptive guess.
- [x] Verified live: `https://schoolsafetyindex.com/rankings`,
      `/guide/affordable-safe-schools`, `/api/rankings`,
      `/api/rankings/affordable-safe` all return real data; other-site
      unaffected throughout

**Known characteristic, not a bug**: at the default `--min-scoreable 5`
threshold, many small towns have zero reported serious incidents across
their handful of schools and tie at the same top percentile — the "safest"
leaderboard is currently dominated by small-town ties rather than
differentiating among them. Large well-sampled cities (Memphis, Portland,
Austin) still rank highly on their own merits, but a small city needs zero
incidents by chance to tie with them. Raise `--min-scoreable` (e.g. to 15-20)
via `compute-rankings` and re-run if a less tie-heavy leaderboard is wanted;
5 was kept as the shipped default per the approved plan.

## Pending — Future Work

- [ ] Load additional CRDC collection years for real multi-year trend charts
- [ ] Consider a periodic sync script once data updates on a real cadence
      (this project has no daily-scrape sync need yet, unlike other-site —
      CRDC/CCD update biennially/annually, not daily)
- [ ] Verify certbot auto-renewal actually fires (check `certbot renew --dry-run`
      closer to the Oct 2026 expiry, or periodically before then)
- [ ] Consider raising `--min-scoreable` for compute-rankings if the
      tie-heavy small-town leaderboard (see above) isn't the desired feel

## Verification commands

```bash
# Public site
curl -I https://schoolsafetyindex.com/
curl -s https://schoolsafetyindex.com/api/stats

# Backend alive on its own port
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "curl -s localhost:8001/api/stats"

# Service status / logs
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "systemctl status school-safety-db"
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "journalctl -u school-safety-db -n 50"

# Confirm nginx config (both sites) is still valid
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "nginx -t"

# Confirm other-site unaffected
curl -I http://<VPS_HOST>/login
```
