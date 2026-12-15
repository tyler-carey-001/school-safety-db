import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { T } from "../styles/tokens.js";
import { US_STATES } from "../constants.js";
import { searchSchools, searchSchoolsMap } from "../api.js";
import PageShell from "../components/PageShell.jsx";
import ScoreChip from "../components/ScoreChip.jsx";
import SchoolMap from "../components/SchoolMap.jsx";

const PAGE_SIZE = 50;

const LEVELS = [
  ["", "All grade levels"],
  ["elementary", "Elementary"],
  ["middle", "Middle"],
  ["high", "High"],
];

// "safest"/"least_safe" must match SORT_ORDERS in web/queries.py.
const SORTS = [
  ["relevance", "Best match"],
  ["safest", "Safest first"],
  ["least_safe", "Least safe first"],
  ["name", "Name (A-Z)"],
];

export default function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [q, setQ] = useState(searchParams.get("q") || "");
  const [state, setState] = useState(searchParams.get("state") || "");
  const [level, setLevel] = useState(searchParams.get("level") || "");
  const [sort, setSort] = useState(searchParams.get("sort") || "relevance");
  const [results, setResults] = useState([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [searched, setSearched] = useState(false);
  const [view, setView] = useState("list"); // "list" | "map"
  const [mapData, setMapData] = useState(null);

  useEffect(() => {
    if (!q.trim() && !state) {
      setResults([]);
      setTotal(0);
      setHasMore(false);
      setSearched(false);
      setMapData(null);
      return;
    }
    const handle = setTimeout(() => {
      searchSchools(q.trim(), state, { limit: PAGE_SIZE, offset: 0, level, sort })
        .then((data) => {
          setResults(data.results);
          setTotal(data.total);
          setHasMore(data.has_more);
          setSearched(true);
        })
        .catch(() => {
          setResults([]);
          setTotal(0);
          setHasMore(false);
          setSearched(true);
        });
    }, 250);
    return () => clearTimeout(handle);
  }, [q, state, level, sort]);

  // Map markers are fetched separately from the list: the list is paged, the
  // map is not, so reusing the list's rows would plot 50 pins while the header
  // claimed hundreds of matches. Sort is deliberately not a dependency — it
  // reorders the list but never changes which schools match.
  useEffect(() => {
    if (view !== "map" || (!q.trim() && !state)) return;
    let cancelled = false;
    searchSchoolsMap(q.trim(), state, { level })
      .then((data) => {
        if (!cancelled) setMapData(data);
      })
      .catch(() => {
        if (!cancelled) setMapData(null);
      });
    return () => {
      cancelled = true;
    };
  }, [view, q, state, level]);

  // Append the next page. Guarded on `loadingMore` so a double-click can't
  // request the same offset twice and duplicate rows in the list.
  function loadMore() {
    if (loadingMore) return;
    setLoadingMore(true);
    searchSchools(q.trim(), state, { limit: PAGE_SIZE, offset: results.length, level, sort })
      .then((data) => {
        setResults((prev) => [...prev, ...data.results]);
        setTotal(data.total);
        setHasMore(data.has_more);
      })
      .catch(() => setHasMore(false))
      .finally(() => setLoadingMore(false));
  }

  // Keep the URL in sync so rankings/other pages can deep-link a search
  // (e.g. /?q=Houston%20ISD&state=TX from the rankings drill-down).
  useEffect(() => {
    const next = {};
    if (q.trim()) next.q = q.trim();
    if (state) next.state = state;
    if (level) next.level = level;
    if (sort !== "relevance") next.sort = sort;
    setSearchParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, state, level, sort]);

  return (
    <PageShell>
      <div
        style={{
          fontSize: 11.5,
          letterSpacing: "0.16em",
          fontWeight: 700,
          color: T.mutedSolid,
          marginBottom: 8,
        }}
      >
        SCHOOL SAFETY REPORTS
      </div>
      <h1 style={{ fontFamily: T.display, fontSize: 34, fontWeight: 700, margin: "0 0 18px" }}>
        Find a school
      </h1>

      <div style={{ display: "flex", gap: 10, marginBottom: 20, flexWrap: "wrap" }}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="School, district, or city name…"
          style={{
            flex: "1 1 260px",
            padding: "10px 14px",
            fontSize: 15,
            border: `1px solid ${T.line}`,
            borderRadius: 8,
            fontFamily: T.body,
          }}
        />
        <select
          value={state}
          onChange={(e) => setState(e.target.value)}
          style={{
            padding: "10px 14px",
            fontSize: 15,
            border: `1px solid ${T.line}`,
            borderRadius: 8,
            fontFamily: T.body,
            background: T.card,
          }}
        >
          {US_STATES.map((s) => (
            <option key={s || "any"} value={s}>
              {s || "All states"}
            </option>
          ))}
        </select>
        <select
          value={level}
          onChange={(e) => setLevel(e.target.value)}
          aria-label="Grade level"
          style={{
            padding: "10px 14px",
            fontSize: 15,
            border: `1px solid ${T.line}`,
            borderRadius: 8,
            fontFamily: T.body,
            background: T.card,
          }}
        >
          {LEVELS.map(([v, label]) => (
            <option key={v || "any"} value={v}>
              {label}
            </option>
          ))}
        </select>
        <select
          value={sort}
          onChange={(e) => setSort(e.target.value)}
          aria-label="Sort results"
          style={{
            padding: "10px 14px",
            fontSize: 15,
            border: `1px solid ${T.line}`,
            borderRadius: 8,
            fontFamily: T.body,
            background: T.card,
          }}
        >
          {SORTS.map(([v, label]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>
        {results.length > 0 && (
          <div
            style={{ display: "flex", border: `1px solid ${T.line}`, borderRadius: 8, overflow: "hidden" }}
          >
            {["list", "map"].map((v) => (
              <button
                key={v}
                onClick={() => setView(v)}
                style={{
                  padding: "10px 16px",
                  fontSize: 14,
                  fontWeight: 600,
                  border: "none",
                  cursor: "pointer",
                  background: view === v ? T.ink : T.card,
                  color: view === v ? "#fff" : T.ink,
                }}
              >
                {v === "list" ? "List" : "Map"}
              </button>
            ))}
          </div>
        )}
      </div>

      {searched && results.length === 0 && (
        <p style={{ color: T.mutedSolid }}>No schools matched that search yet.</p>
      )}

      {searched && results.length > 0 && view === "list" && (
        <p style={{ fontSize: 13.5, color: T.mutedSolid, margin: "0 0 12px" }}>
          {results.length < total
            ? `Showing ${results.length} of ${total.toLocaleString()} matching schools`
            : `${total.toLocaleString()} matching ${total === 1 ? "school" : "schools"}`}
        </p>
      )}

      {view === "map" && results.length > 0 && (
        <div style={{ marginBottom: 16 }}>
          {/* State the map's own coverage rather than the list's — the two
              differ whenever a school lacks coordinates or the cap kicks in,
              and an unexplained gap reads as missing data. */}
          <p style={{ fontSize: 13.5, color: T.mutedSolid, margin: "0 0 12px" }}>
            {!mapData
              ? "Loading map…"
              : mapData.truncated
                ? `Showing the first ${mapData.plotted.toLocaleString()} of ${mapData.total.toLocaleString()} matching schools — narrow your search to map them all`
                : mapData.plotted < mapData.total
                  ? `Mapping ${mapData.plotted.toLocaleString()} of ${mapData.total.toLocaleString()} matching schools (${(mapData.total - mapData.plotted).toLocaleString()} have no location on file)`
                  : `Mapping all ${mapData.plotted.toLocaleString()} matching ${mapData.plotted === 1 ? "school" : "schools"}`}
          </p>
          <SchoolMap schools={mapData ? mapData.markers : []} />
        </div>
      )}

      {view === "list" && (
        <div>
          {results.map((r) => (
            <Link
              key={r.nces_school_id}
              to={`/schools/${r.nces_school_id}`}
              style={{ textDecoration: "none", color: "inherit" }}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  background: T.card,
                  border: `1px solid ${T.line}`,
                  borderRadius: 10,
                  padding: "14px 18px",
                  marginBottom: 10,
                }}
              >
                <div>
                  <div style={{ fontWeight: 600, fontSize: 15.5 }}>{r.name}</div>
                  <div style={{ fontSize: 13, color: T.mutedSolid }}>
                    {r.district_name}
                    {r.city ? ` · ${r.city}, ${r.state}` : ""}
                  </div>
                </div>
                <ScoreChip score={r.safety_score} scoreable={r.scoreable} />
              </div>
            </Link>
          ))}

          {hasMore && (
            <button
              onClick={loadMore}
              disabled={loadingMore}
              style={{
                width: "100%",
                padding: "12px 18px",
                fontSize: 14.5,
                fontWeight: 600,
                fontFamily: T.body,
                color: T.ink,
                background: T.card,
                border: `1px solid ${T.line}`,
                borderRadius: 10,
                cursor: loadingMore ? "default" : "pointer",
                opacity: loadingMore ? 0.6 : 1,
              }}
            >
              {loadingMore ? "Loading…" : `Show ${Math.min(PAGE_SIZE, total - results.length)} more`}
            </button>
          )}
        </div>
      )}
    </PageShell>
  );
}
