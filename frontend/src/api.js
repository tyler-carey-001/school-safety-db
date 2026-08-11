// Same-origin in both dev (via vite.config.js proxy) and prod (via nginx),
// so no environment-conditional base URL is needed here.

async function getJSON(path) {
  const res = await fetch(path);
  if (!res.ok) {
    const err = new Error(`Request failed: ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

export function searchSchools(q, state, { limit = 50, offset = 0, level, sort } = {}) {
  const params = new URLSearchParams({ q, limit, offset });
  if (state) params.set("state", state);
  if (level) params.set("level", level);
  if (sort && sort !== "relevance") params.set("sort", sort);
  return getJSON(`/api/schools/search?${params.toString()}`);
}

// All matches with coordinates (capped server-side), not just the loaded page —
// the map should not silently show a subset of what the list says it found.
export function searchSchoolsMap(q, state, { level } = {}) {
  const params = new URLSearchParams({ q });
  if (state) params.set("state", state);
  if (level) params.set("level", level);
  return getJSON(`/api/schools/search/map?${params.toString()}`);
}

export function getSchool(ncesId) {
  return getJSON(`/api/schools/${encodeURIComponent(ncesId)}`);
}

// Unused by the SPA since /rankings became pre-rendered (the API endpoint
// itself stays — it is public and the static generator is not its only
// consumer). Kept so a future client feature doesn't re-derive it.
export function getRankings({ level = "city", state, order = "safest", limit = 50 } = {}) {
  const params = new URLSearchParams({ level, order, limit });
  if (state) params.set("state", state);
  return getJSON(`/api/rankings?${params.toString()}`);
}

export function getAffordableSafe({ state, pricePercentileMax = 25, limit = 20 } = {}) {
  const params = new URLSearchParams({
    price_percentile_max: pricePercentileMax,
    limit,
  });
  if (state) params.set("state", state);
  return getJSON(`/api/rankings/affordable-safe?${params.toString()}`);
}
