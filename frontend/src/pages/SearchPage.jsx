import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { T, scoreColor } from "../styles/tokens.js";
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

// The values "safest"/"least_safe" must match SORT_ORDERS in web/queries.py.
// Only the labels are worded for readers.
const SORTS = [
  ["relevance", "Best match"],
  ["safest", "Highest score first"],
  ["least_safe", "Lowest score first"],
  ["name", "Name (A-Z)"],
];

// Swatch colours come from scoreColor so the legend can never drift from the
// chips and map markers it explains.
const LEGEND = [
  [scoreColor(70), "70 and up: fewer reported incidents than most schools"],
  [scoreColor(45), "45 to 69: middle"],
  [scoreColor(0), "Under 45: more reported incidents than most"],
  [scoreColor(null), "No score: not enough data"],
];

function ScoreLegend() {
  return (
    <p
      data-testid="score-legend"
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: "4px 14px",
        fontSize: 12.5,
        color: T.mutedSolid,
        margin: "0 0 12px",
      }}
    >
      {LEGEND.map(([color, text]) => (
        <span key={text} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span
            aria-hidden="true"
            style={{
              width: 10,
              height: 10,
              borderRadius: 3,
              background: color,
              display: "inline-block",
              flexShrink: 0,
            }}
          />
          {text}
        </span>
      ))}
      <a href="/methodology" style={{ color: T.ink, fontWeight: 600 }}>
        What the score means
      </a>
    </p>
  );
}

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
  // A failed request is its own state. It must never look like "no matches"
  // (first page) or like the end of the list (later pages).
  const [searchFailed, setSearchFailed] = useState(false);
  const [loadMoreFailed, setLoadMoreFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [view, setView] = useState("list"); // "list" | "map"
  const [mapData, setMapData] = useState(null);

  useEffect(() => {
    if (!q.trim() && !state) {
      setResults([]);
      setTotal(0);
      setHasMore(false);
      setSearched(false);
      setSearchFailed(false);
      setLoadMoreFailed(false);
      setMapData(null);
      return;
    }
    // `cancelled` drops a slow response that arrives after a newer search has
    // started, so an old result or an old error can't overwrite the new one.
    let cancelled = false;
    const handle = setTimeout(() => {
      searchSchools(q.trim(), state, { limit: PAGE_SIZE, offset: 0, level, sort })
        .then((data) => {
          if (cancelled) return;
          setResults(data.results);
          setTotal(data.total);
          setHasMore(data.has_more);
          setSearchFailed(false);
          setLoadMoreFailed(false);
          setSearched(true);
        })
        .catch(() => {
          if (cancelled) return;
          setResults([]);
          setTotal(0);
          setHasMore(false);
          setSearchFailed(true);
          setLoadMoreFailed(false);
          setSearched(true);
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(handle);
    };
  }, [q, state, level, sort, retry]);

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
    setLoadMoreFailed(false);
    searchSchools(q.trim(), state, { limit: PAGE_SIZE, offset: results.length, level, sort })
      .then((data) => {
        setResults((prev) => [...prev, ...data.results]);
        setTotal(data.total);
        setHasMore(data.has_more);
      })
      // Keep the button: hiding it would make a cut-off list look complete.
      .catch(() => setLoadMoreFailed(true))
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

      {!q.trim() && !state && (
        <p style={{ fontSize: 15, lineHeight: 1.5, color: T.ink, margin: "0 0 18px" }}>
          Safety scores for U.S. public schools, built from federal incident reports for the 2021-22 school
          year. A higher score means fewer reported serious incidents.
        </p>
      )}

      <div style={{ display: "flex", gap: 10, marginBottom: 20, flexWrap: "wrap" }}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="School, district, or city (e.g. Sparks)"
          aria-label="Search by school, district or city"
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
          aria-label="State"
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
                aria-pressed={view === v}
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

      {searched && searchFailed && (
        <div role="alert" style={{ color: T.ink }}>
          <p style={{ margin: "0 0 10px" }}>
            Search is unavailable right now. This is a problem on our side, not with your search.
          </p>
          <button
            onClick={() => setRetry((n) => n + 1)}
            style={{
              padding: "10px 16px",
              fontSize: 14,
              fontWeight: 600,
              fontFamily: T.body,
              color: T.ink,
              background: T.card,
              border: `1px solid ${T.line}`,
              borderRadius: 8,
              cursor: "pointer",
            }}
          >
            Try again
          </button>
        </div>
      )}

      {searched && !searchFailed && results.length === 0 && (
        <p role="status" aria-live="polite" style={{ color: T.mutedSolid }}>
          No schools matched that search yet.
        </p>
      )}

      {searched && results.length > 0 && <ScoreLegend />}

      {searched && results.length > 0 && view === "list" && (
        <p
          role="status"
          aria-live="polite"
          style={{ fontSize: 13.5, color: T.mutedSolid, margin: "0 0 12px" }}
        >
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
          <p
            role="status"
            aria-live="polite"
            style={{ fontSize: 13.5, color: T.mutedSolid, margin: "0 0 12px" }}
          >
            {!mapData
              ? "Loading map…"
              : mapData.truncated
                ? `Showing the first ${mapData.plotted.toLocaleString()} of ${mapData.total.toLocaleString()} matching schools. Narrow your search to map them all.`
                : mapData.plotted < mapData.total
                  ? `Mapping ${mapData.plotted.toLocaleString()} of ${mapData.total.toLocaleString()} matching schools (${(mapData.total - mapData.plotted).toLocaleString()} have no location on file)`
                  : `Mapping all ${mapData.plotted.toLocaleString()} matching ${mapData.plotted === 1 ? "school" : "schools"}`}
          </p>
          <SchoolMap schools={mapData ? mapData.markers : []} />
        </div>
      )}

      {view === "list" && (
        <div>
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {results.map((r) => (
              <li key={r.nces_school_id}>
                <Link
                  to={`/schools/${r.nces_school_id}`}
                  style={{ display: "block", textDecoration: "none", color: "inherit", marginBottom: 10 }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 12,
                      background: T.card,
                      border: `1px solid ${T.line}`,
                      borderRadius: 10,
                      padding: "14px 18px",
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
              </li>
            ))}
          </ul>

          {hasMore && loadMoreFailed && (
            <p role="alert" style={{ fontSize: 13.5, color: T.ink, margin: "0 0 10px" }}>
              Could not load more schools. The list above is incomplete: {results.length.toLocaleString()} of{" "}
              {total.toLocaleString()} shown.
            </p>
          )}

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
              {loadingMore
                ? "Loading…"
                : loadMoreFailed
                  ? "Try again"
                  : `Show ${Math.min(PAGE_SIZE, total - results.length)} more`}
            </button>
          )}
        </div>
      )}
    </PageShell>
  );
}
