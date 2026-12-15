import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getAffordableSafe, getRankings, getSchool, searchSchools, searchSchoolsMap } from "./api.js";

function okResponse(body) {
  return { ok: true, status: 200, json: () => Promise.resolve(body) };
}

// Parse the URL handed to fetch so assertions don't depend on param order.
function requested() {
  const [path] = fetch.mock.calls.at(-1);
  const url = new URL(path, "http://localhost");
  return { pathname: url.pathname, params: Object.fromEntries(url.searchParams), raw: path };
}

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(okResponse({ ok: 1 }))),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("searchSchools", () => {
  it("sends q with default limit and offset, and omits empty filters", async () => {
    await searchSchools("Lincoln", "");
    const { pathname, params } = requested();
    expect(pathname).toBe("/api/schools/search");
    expect(params).toEqual({ q: "Lincoln", limit: "50", offset: "0" });
  });

  it("includes state, level and a non-default sort when given", async () => {
    await searchSchools("Lincoln", "NE", { limit: 10, offset: 20, level: "high", sort: "safest" });
    expect(requested().params).toEqual({
      q: "Lincoln",
      limit: "10",
      offset: "20",
      state: "NE",
      level: "high",
      sort: "safest",
    });
  });

  it("leaves sort off the URL when it is the default 'relevance'", async () => {
    await searchSchools("Lincoln", "", { sort: "relevance" });
    expect(requested().params).not.toHaveProperty("sort");
  });

  it("URL-encodes the query text", async () => {
    await searchSchools("Houston ISD & Co/1", "TX");
    const { raw, params } = requested();
    expect(raw).toContain("q=Houston+ISD+%26+Co%2F1");
    expect(params.q).toBe("Houston ISD & Co/1");
  });

  it("resolves with the parsed JSON body", async () => {
    fetch.mockResolvedValueOnce(okResponse({ results: [], total: 0, has_more: false }));
    await expect(searchSchools("x", "")).resolves.toEqual({ results: [], total: 0, has_more: false });
  });
});

describe("searchSchoolsMap", () => {
  it("hits the map endpoint with q only when no filters are set", async () => {
    await searchSchoolsMap("Lincoln", "");
    const { pathname, params } = requested();
    expect(pathname).toBe("/api/schools/search/map");
    expect(params).toEqual({ q: "Lincoln" });
  });

  it("passes state and level but never paging or sort", async () => {
    await searchSchoolsMap("Lincoln", "NE", { level: "middle" });
    expect(requested().params).toEqual({ q: "Lincoln", state: "NE", level: "middle" });
  });
});

describe("getSchool", () => {
  it("requests the school by NCES id", async () => {
    await getSchool("010000500870");
    expect(requested().raw).toBe("/api/schools/010000500870");
  });

  it("percent-encodes characters that would break the path", async () => {
    await getSchool("06/01 23?x");
    expect(requested().raw).toBe("/api/schools/06%2F01%2023%3Fx");
  });
});

describe("getRankings", () => {
  it("uses city / safest / 50 defaults and omits state", async () => {
    await getRankings();
    const { pathname, params } = requested();
    expect(pathname).toBe("/api/rankings");
    expect(params).toEqual({ level: "city", order: "safest", limit: "50" });
  });

  it("passes explicit options through", async () => {
    await getRankings({ level: "district", state: "CA", order: "least_safe", limit: 5 });
    expect(requested().params).toEqual({ level: "district", order: "least_safe", limit: "5", state: "CA" });
  });
});

describe("getAffordableSafe", () => {
  it("maps pricePercentileMax to the snake_case API param with defaults", async () => {
    await getAffordableSafe();
    const { pathname, params } = requested();
    expect(pathname).toBe("/api/rankings/affordable-safe");
    expect(params).toEqual({ price_percentile_max: "25", limit: "20" });
  });

  it("includes state and custom values when given", async () => {
    await getAffordableSafe({ state: "OH", pricePercentileMax: 10, limit: 3 });
    expect(requested().params).toEqual({ price_percentile_max: "10", limit: "3", state: "OH" });
  });
});

describe("error handling", () => {
  it("rejects with the HTTP status on a non-OK response, without parsing the body", async () => {
    const json = vi.fn();
    fetch.mockResolvedValueOnce({ ok: false, status: 404, json });
    const err = await getSchool("999999999999").catch((e) => e);
    expect(err).toBeInstanceOf(Error);
    expect(err.message).toBe("Request failed: 404");
    expect(err.status).toBe(404);
    expect(json).not.toHaveBeenCalled();
  });

  it("surfaces server errors the same way", async () => {
    fetch.mockResolvedValueOnce({ ok: false, status: 500, json: vi.fn() });
    await expect(searchSchools("x", "")).rejects.toMatchObject({ status: 500 });
  });

  it("propagates a JSON parse failure from an OK response", async () => {
    fetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: () => Promise.reject(new SyntaxError("Unexpected token <")),
    });
    await expect(getSchool("010000500870")).rejects.toThrow(SyntaxError);
  });

  it("propagates network failures from fetch itself", async () => {
    fetch.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(getRankings()).rejects.toThrow("Failed to fetch");
  });
});
