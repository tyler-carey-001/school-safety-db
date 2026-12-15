#!/usr/bin/env bash
# smoke.sh: check that a running stack serves the app correctly.
#
#   bash scripts/smoke.sh [WEB_BASE] [API_BASE]
#   defaults: http://localhost:8080  http://localhost:8001
#
# Runs against the docker-compose stack with sample data (`make up`). The
# checks mirror the ones in scripts/deploy.sh: real pages must return 200,
# junk must return a real 404, and JSON endpoints must return JSON (an
# unknown /api path falls through to HTML with a 200).
set -euo pipefail

WEB="${1:-http://localhost:8080}"
API="${2:-http://localhost:8001}"
SCHOOL_ID=320048000201          # Agnes Risley Elementary, Sparks NV (in fixtures/sample.sql)
fail=0

check_status() {  # url expected_code
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' "$1")
  if [ "$code" = "$2" ]; then echo "ok   $2 $1"; else echo "FAIL $1 returned $code, expected $2"; fail=1; fi
}

check_body() {  # url needle description
  local body
  body=$(curl -fsS "$1" || true)   # capture first: never pipe curl into grep -q (see docs/OPERATIONS.md)
  if grep -q -- "$2" <<<"$body"; then echo "ok   $3"; else echo "FAIL $3 ($1 lacks '$2')"; fail=1; fi
}

check_json() {  # url
  local ct
  ct=$(curl -s -o /dev/null -w '%{content_type}' "$1")
  case "$ct" in application/json*) echo "ok   json $1" ;; *) echo "FAIL $1 returned '$ct', expected JSON"; fail=1 ;; esac
}

# Pages: pre-rendered tiers plus the SPA routes
for path in / /states /states/nv /districts /districts/nv/washoe-county-school-district \
            /cities/nv/reno /rankings /rankings/districts/nv /methodology /limitations \
            /guide/affordable-safe-schools "/schools/$SCHOOL_ID"; do
  check_status "$WEB$path" 200
done
check_status "$WEB/zzz-smoke-check-404" 404
check_body "$WEB/" "ssi:prerendered-home:start" "homepage has pre-rendered content"
check_body "$WEB/schools/$SCHOOL_ID" "AGNES RISLEY" "school page is the static page, not the SPA shell"
check_body "$WEB/schools/$SCHOOL_ID" "school-map" "school page embeds the map"

# API through nginx and directly
check_json "$WEB/api/stats"
check_json "$WEB/api/health"
check_json "$WEB/api/schools/search/map?q=Washoe+County"
check_body "$WEB/api/schools/search?q=Washoe+County&limit=5" '"total"' "search returns a total"
check_body "$WEB/api/schools/$SCHOOL_ID" '"nces_school_id"' "school report JSON"
check_status "$API/docs" 200
check_json "$API/openapi.json"

if [ "$fail" -ne 0 ]; then echo "smoke: FAILED"; exit 1; fi
echo "smoke: all checks passed"
