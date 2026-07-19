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
- **Site**: NOT publicly reachable yet — see "Bare-IP routing" note below
- **Deployed**: 2026-07-19 — 102,067 schools / 87,891 scoreable / 1,619,318
  incident rows loaded from real CCD 2021-22 Directory + CRDC 2021-22 data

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

## Bare-IP routing — DEFERRED (project decision)

OtherProject currently claims `<VPS_HOST>:80` as its only nginx server
block (no domain yet). Adding this project's own block with no domain of its
own would compete for the same bare-IP catch-all — nginx can only route by
`server_name`. **Decision**: defer public reachability. Verify this
deployment only via SSH-local `curl localhost:8001/api/...` — do not expect
`http://<VPS_HOST>` to reach school-safety-db; other-site keeps it.

## Pending — Future Work

- [ ] Buy a domain for this project, point its DNS A record at <VPS_HOST>
- [ ] Update the nginx block's `server_name` to that domain
- [ ] `certbot --nginx -d yourdomain.com`
- [ ] Update `.env`: `APP_ENV=production`, `CORS_ORIGINS=https://yourdomain.com`
- [ ] `systemctl restart school-safety-db`
- [ ] Load additional CRDC collection years for real multi-year trend charts
- [ ] Consider a periodic sync script once data updates on a real cadence
      (this project has no daily-scrape sync need yet, unlike other-site —
      CRDC/CCD update biennially/annually, not daily)

## Verification commands

```bash
# Backend alive on its own port (SSH-local only — see bare-IP note above)
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "curl -s localhost:8001/api/stats"

# Service status / logs
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "systemctl status school-safety-db"
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "journalctl -u school-safety-db -n 50"

# Confirm the new nginx block didn't break other-site's existing config
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "nginx -t"
```
