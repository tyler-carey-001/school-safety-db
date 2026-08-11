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

export function searchSchools(q, state, { limit = 50, offset = 0 } = {}) {
  const params = new URLSearchParams({ q, limit, offset });
  if (state) params.set("state", state);
  return getJSON(`/api/schools/search?${params.toString()}`);
}

export function getSchool(ncesId) {
  return getJSON(`/api/schools/${encodeURIComponent(ncesId)}`);
}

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
