#!/usr/bin/env bash
# sync_to_vps.sh — sync code + built frontend + DB to the VPS.
#
# Simpler than OtherProject's sync_to_vps.sh: no visitor/session-preserving
# dance needed here (no auth, no live writes at request time — this DB is
# batch-updated periodically, not written to during normal operation).
#
# Run manually: bash scripts/sync_to_vps.sh

set -euo pipefail

VPS_USER="root"
VPS_HOST="<VPS_HOST>"
VPS_PATH="/opt/school-safety-db"
SSH_KEY="$HOME/.ssh/vps_key"
LOCAL_PROJECT="<repo>"
LOCAL_DB="$LOCAL_PROJECT/data/school_safety.db"

SSH_OPTS="-i $SSH_KEY -o StrictHostKeyChecking=no -o ServerAliveInterval=15 -o ServerAliveCountMax=6"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

log "=== school-safety-db VPS sync started ==="

log "--- Building frontend ---"
(cd "$LOCAL_PROJECT/frontend" && npm run build)

# Generates real, crawlable HTML per school into frontend/dist/schools/ —
# MUST run after the vite build above, since `vite build` empties dist/ on
# every run and would wipe these otherwise. See pipeline/static_pages.py.
log "--- Generating static school pages ---"
(
  source "$(conda info --base)/etc/profile.d/conda.sh"
  conda activate school-safety-db
  cd "$LOCAL_PROJECT"
  python -m school_safety_db generate-static-pages
)

log "--- Syncing app code + built frontend ---"
ssh $SSH_OPTS "$VPS_USER@$VPS_HOST" "mkdir -p $VPS_PATH"
rsync -avz --update \
  --exclude='.env*' \
  --exclude='data/' \
  --exclude='__pycache__/' \
  --exclude='*.pyc' \
  --exclude='*.egg-info/' \
  --exclude='.git/' \
  --exclude='frontend/node_modules/' \
  --exclude='frontend/src/' \
  -e "ssh $SSH_OPTS" \
  "$LOCAL_PROJECT/" \
  "$VPS_USER@$VPS_HOST:$VPS_PATH/"

log "--- Syncing database ---"
VPS_DB="$VPS_PATH/data/school_safety.db"
ssh $SSH_OPTS "$VPS_USER@$VPS_HOST" "systemctl stop school-safety-db && \
  rm -f ${VPS_DB}-shm ${VPS_DB}-wal && \
  echo 'service stopped, WAL cleared'"

rsync -avz --checksum \
  -e "ssh $SSH_OPTS" \
  "$LOCAL_DB" \
  "$VPS_USER@$VPS_HOST:$VPS_PATH/data/"

# rsync (run over an SSH session as root) preserves the LOCAL file's owner —
# the service runs as www-data and calls init_db() on every startup, so a
# root/other-uid-owned db file makes it crash-loop with "attempt to write a
# readonly database." Must re-chown after every DB sync, not just once at
# initial deploy.
ssh $SSH_OPTS "$VPS_USER@$VPS_HOST" "chown -R www-data:www-data $VPS_PATH/data"

ssh $SSH_OPTS "$VPS_USER@$VPS_HOST" "systemctl start school-safety-db && echo 'service restarted'"

log "=== Sync complete ==="
