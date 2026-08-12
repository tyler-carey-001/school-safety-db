#!/usr/bin/env bash
# deploy.sh — build & deploy from the VPS dev copy to production, on the VPS.
#
# This replaces the Mac-side sync_to_vps.sh (retired 2026-08-02 when the VPS
# became the primary dev machine — see CLAUDE.md "VPS-primary development").
# Flow: test -> build SPA -> sync code+SPA to prod -> migrate the prod DB ->
# restart the API + health-check -> regenerate static pages against the PROD
# database. Migrations run before the restart and page generation after it;
# see the comments at those two steps for why each ordering is load-bearing.
#
# Layout assumptions:
#   dev  = /opt/school-safety-db-dev   (this repo, .venv, dev DB copy)
#   prod = /opt/school-safety-db       (nginx serves frontend/dist, systemd
#                                       unit runs the conda env's python)
#
# Page generation runs IN PROD, against prod's .env/DB, and intentionally
# happens in-place (files are overwritten one by one, never a dist/ wipe) so
# the live site keeps serving throughout the ~7-minute regeneration.

set -euo pipefail
umask 022

DEV=/opt/school-safety-db-dev
PROD=/opt/school-safety-db
PY_DEV="$DEV/.venv/bin/python"
PY_PROD=/opt/miniconda3/envs/school-safety-db/bin/python

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

log "1/7 Tests (dev venv, dev DB)"
(cd "$DEV" && "$PY_DEV" -m pytest tests/ -q)

log "2/7 Frontend build (vite)"
(cd "$DEV/frontend" && npm run build)

log "3/7 Sync code + built SPA to prod"
# Code: no --delete at the top level (prod keeps its data/ and .env); the
# package dir itself does get --delete so removed modules don't linger.
rsync -a --delete "$DEV/school_safety_db/" "$PROD/school_safety_db/"
rsync -a --delete "$DEV/tests/" "$PROD/tests/"
rsync -a "$DEV/pyproject.toml" "$DEV/CLAUDE.md" "$PROD/"
rsync -a "$DEV/scripts/" "$PROD/scripts/"
rsync -a "$DEV/sql/" "$PROD/sql/"
rsync -a "$DEV/deploy/" "$PROD/deploy/"
# Reviewed editorial fragments. Page generation runs IN PROD with prod as its
# CWD, and seo_pages.EDITORIAL_DIR is CWD-relative — without this the state
# pages regenerate silently without their editorials, which is exactly what
# happened the first time they were published. Drafts are NOT synced: only the
# reviewed, promoted directory crosses into prod.
if [ -d "$DEV/data/editorial_published" ]; then
  mkdir -p "$PROD/data/editorial_published"
  rsync -a --delete "$DEV/data/editorial_published/" "$PROD/data/editorial_published/"
fi
# SPA build: hashed bundles under assets/ can be --delete'd safely; the new
# index.html referencing them lands in the same step. Generated pages
# (schools/, cities/, states/, sitemap*) live only in prod and are untouched.
rsync -a --delete "$DEV/frontend/dist/assets/" "$PROD/frontend/dist/assets/"
rsync -a "$DEV/frontend/dist/index.html" "$PROD/frontend/dist/index.html"

log "4/7 Refresh prod install (picks up dependency changes, if any)"
"$PY_PROD" -m pip install -q -e "$PROD" >/dev/null

# Before the restart, deliberately: a new API process reading a not-yet-migrated
# database is the bad ordering. --check also diffs the live schema against a
# fresh schema.sqlite.sql build and exits 1 on drift (a column added to the
# schema file with no matching migration), which `set -e` turns into an aborted
# deploy. Until this step existed, schema edits were silent no-ops in prod.
log "5/7 Apply schema migrations to prod DB"
(cd "$PROD" && "$PY_PROD" -m school_safety_db migrate --check)

# Restart BEFORE the long page regeneration, not after (reordered 2026-08-11).
# Step 3 puts the new SPA bundle live the instant it lands — nginx serves it off
# disk with no restart — while the API keeps running the old code until this
# restart. Doing the ~7-minute regeneration in between left that mismatch open
# the whole time, and a deploy killed during it stranded prod there: the new
# frontend called an endpoint the running API didn't have and got nginx's SPA
# HTML fallback back instead of JSON. Static page generation doesn't touch the
# API process, so it is safe to do after. Window is now ~2s, not ~7min.
log "6/7 Restart API + health checks"
systemctl restart school-safety-db
sleep 2
systemctl is-active --quiet school-safety-db || { echo "SERVICE NOT ACTIVE"; exit 1; }
curl -fsS -o /dev/null http://127.0.0.1:8001/api/stats
curl -fsS -o /dev/null https://schoolsafetyindex.com/robots.txt

# A JSON endpoint answering with HTML means the request fell through to nginx's
# SPA fallback because the running API lacks that route — i.e. the restart above
# didn't pick up the new code. Assert the content type, not just a 200.
map_ct=$(curl -fsS -o /dev/null -w '%{content_type}' \
  "http://127.0.0.1:8001/api/schools/search/map?q=Washoe+County")
case "$map_ct" in
  application/json*) ;;
  *) echo "MAP ENDPOINT RETURNED $map_ct (expected JSON — stale API process?)"; exit 1 ;;
esac

# NOT `curl ... | grep -q ...`: grep -q exits the moment it matches, SIGPIPEs
# curl mid-write (exit 23), and `set -o pipefail` then aborts this script one
# line short of "Deploy complete." — a *successful* deploy reporting failure.
# Capture first, match second, so each command's status is judged on its own.
states_html=$(curl -fsS https://schoolsafetyindex.com/states)
grep -q "School safety by state" <<<"$states_html" || {
  echo "STATES PAGE MISSING EXPECTED CONTENT"; exit 1;
}

# Search must return a total alongside its page — without it the UI silently
# renders a truncated result list as if it were the complete set of matches.
search_json=$(curl -fsS "http://127.0.0.1:8001/api/schools/search?q=Washoe+County&limit=25")
grep -q '"total"' <<<"$search_json" || { echo "SEARCH MISSING total"; exit 1; }

# An unknown path must 404, not return 200 + the SPA shell. A soft 404 tells
# crawlers every URL on the domain is a valid page; it is also invisible to any
# check that only looks at status codes of pages that DO exist. No -f here:
# curl would exit non-zero on the 404 we are asking for.
notfound=$(curl -s -o /dev/null -w '%{http_code}' https://schoolsafetyindex.com/zzz-deploy-check-404)
[ "$notfound" = "404" ] || { echo "SOFT 404 REGRESSION: unknown path returned $notfound"; exit 1; }


# Last, and safe to interrupt: these overwrite generated pages in place with
# content the live site is already serving, so a killed run leaves prod
# consistent — only some pages are staler than others.
log "7/7 Regenerate static pages against prod DB (~1-7 min)"
(cd "$PROD" \
  && "$PY_PROD" -m school_safety_db generate-static-pages \
  && "$PY_PROD" -m school_safety_db generate-geo-pages \
  && "$PY_PROD" -m school_safety_db generate-sitemap)

# Route assertions run HERE, after regeneration, not with the step-6 API health
# checks: a deploy that introduces a new page (as this one did with /districts,
# /cities and the pre-rendered guide) writes it in step 7, so checking earlier
# would fail on a page that does not exist yet.
#
# These exist because tightening try_files to stop /districts 301-then-403ing
# also removed the directory-index step that resolved "/" to /index.html — the
# homepage served the 404 PAGE with a 404 STATUS, and every existing check
# still passed. Assert the pages that must exist, not only that junk 404s.
log "Verifying routes"
for path in / /methodology /limitations /rankings /districts /cities \
            /guide/affordable-safe-schools /states /states/nv; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "https://schoolsafetyindex.com${path}")
  [ "$code" = "200" ] || { echo "BROKEN ROUTE: ${path} returned ${code}"; exit 1; }
done

# 200 is not enough for the homepage: it is both the site root and nginx's SPA
# fallback target, so serving the wrong file still returns 200-shaped success.
home=$(curl -fsS https://schoolsafetyindex.com/)
grep -q "ssi:prerendered-home:start" <<<"$home" || {
  echo "HOMEPAGE LOST ITS PRERENDERED CONTENT"; exit 1; }

log "Deploy complete."
