# VPS Deployment Guide — School Safety DB

Deploys as a **second site** alongside other-site on the already-provisioned
VPS (`<VPS_HOST>`). nginx, certbot, conda, and the SSH automation key already
exist there — this guide only covers what's specific to this project. See
`<other-project>/CLAUDE.md`'s "Hosting multiple projects/sites"
section for the general convention this follows.

## Step 1 — Build the frontend locally

Never install Node on the VPS — only the built static files travel there.

```bash
cd "<repo>/frontend"
npm ci
npm run build
```

## Step 2 — Sync code + data to the VPS

```bash
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "mkdir -p /opt/school-safety-db"

rsync -avz --update \
  --exclude='.env*' --exclude='data/' --exclude='__pycache__/' \
  --exclude='*.egg-info/' --exclude='.git/' \
  --exclude='frontend/node_modules/' --exclude='frontend/src/' \
  -e "ssh -i ~/.ssh/vps_key" \
  "<repo>/" \
  <VPS_USER>@<VPS_HOST>:/opt/school-safety-db/

# Populated DB (run after loading real CCD/CRDC data locally — see CLAUDE.md)
rsync -avz --checksum \
  -e "ssh -i ~/.ssh/vps_key" \
  "<repo>/data/school_safety.db" \
  <VPS_USER>@<VPS_HOST>:/opt/school-safety-db/data/
```

Or use `scripts/sync_to_vps.sh`, which wraps the above.

## Step 3 — Conda env + install

```bash
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST>
conda create -n school-safety-db python=3.12 -y
conda activate school-safety-db
cd /opt/school-safety-db
pip install -e .
```

## Step 4 — Configure environment

```bash
cat > /opt/school-safety-db/.env <<'EOF'
APP_ENV=development
DATABASE_URL=sqlite:////opt/school-safety-db/data/school_safety.db
CORS_ORIGINS=*
EOF
```

`APP_ENV=development` is intentional — there's no domain/TLS yet, same
reasoning as other-site's current live config.

## Step 5 — Initialize the database

```bash
cd /opt/school-safety-db
conda activate school-safety-db
python -m school_safety_db init
```

Idempotent — safe to run even after the populated `.db` has already been
rsynced in.

## Step 6 — systemd service

```bash
cp /opt/school-safety-db/deploy/school-safety-db.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now school-safety-db

systemctl status school-safety-db
journalctl -u school-safety-db -f
```

## Step 7 — nginx (deferred until a domain exists)

`deploy/school-safety-db.nginx.conf` has a placeholder `server_name
YOUR_DOMAIN` — leave it in `sites-available` **without** symlinking to
`sites-enabled` until you have a real domain. other-site's own nginx
block already claims the bare IP and the catch-all (`server_name
<VPS_HOST> _;`), so this project isn't reachable at `http://<VPS_HOST>`
either way — verify via SSH-local curl in the meantime (Step 8).

Once you have a domain:
```bash
sed -i 's/YOUR_DOMAIN/yourdomain.com/g' /opt/school-safety-db/deploy/school-safety-db.nginx.conf
cp /opt/school-safety-db/deploy/school-safety-db.nginx.conf /etc/nginx/sites-available/school-safety-db
ln -s /etc/nginx/sites-available/school-safety-db /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
certbot --nginx -d yourdomain.com
```

## Step 8 — Verify (before a domain exists)

```bash
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "curl -s localhost:8001/api/stats"
ssh -i ~/.ssh/vps_key <VPS_USER>@<VPS_HOST> "systemctl status school-safety-db"
```

## Ongoing operations

| Task | Command |
|---|---|
| View live logs | `journalctl -u school-safety-db -f` |
| Restart app | `systemctl restart school-safety-db` |
| Update code + data | `bash scripts/sync_to_vps.sh` (from local machine) |
| Rebuild frontend after UI changes | `cd frontend && npm run build`, then re-sync |

## File ownership

The service runs as `www-data`:
```bash
chown -R www-data:www-data /opt/school-safety-db/data
```
