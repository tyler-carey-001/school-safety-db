import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { T } from "../styles/tokens.js";
import { US_STATES } from "../constants.js";
import { searchSchools } from "../api.js";
import PageShell from "../components/PageShell.jsx";
import ScoreChip from "../components/ScoreChip.jsx";
import SchoolMap from "../components/SchoolMap.jsx";

const PAGE_SIZE = 50;

export default function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [q, setQ] = useState(searchParams.get("q") || "");
  const [state, setState] = useState(searchParams.get("state") || "");
  const [results, setResults] = useState([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [searched, setSearched] = useState(false);
  const [view, setView] = useState("list"); // "list" | "map"

  useEffect(() => {
    if (!q.trim() && !state) {
      setResults([]);
      setTotal(0);
      setHasMore(false);
      setSearched(false);
      return;
    }
    const handle = setTimeout(() => {
      searchSchools(q.trim(), state, { limit: PAGE_SIZE, offset: 0 })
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
  }, [q, state]);

  // Append the next page. Guarded on `loadingMore` so a double-click can't
  // request the same offset twice and duplicate rows in the list.
  function loadMore() {
    if (loadingMore) return;
    setLoadingMore(true);
    searchSchools(q.trim(), state, { limit: PAGE_SIZE, offset: results.length })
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
    setSearchParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, state]);

  return (
    <PageShell>
      <div style={{ fontSize: 11.5, letterSpacing: "0.16em", fontWeight: 700, color: T.mutedSolid, marginBottom: 8 }}>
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
            flex: "1 1 260px", padding: "10px 14px", fontSize: 15,
            border: `1px solid ${T.line}`, borderRadius: 8, fontFamily: T.body,
          }}
        />
        <select
          value={state}
          onChange={(e) => setState(e.target.value)}
          style={{
            padding: "10px 14px", fontSize: 15, border: `1px solid ${T.line}`,
            borderRadius: 8, fontFamily: T.body, background: T.card,
          }}
        >
          {US_STATES.map((s) => (
            <option key={s || "any"} value={s}>{s || "All states"}</option>
          ))}
        </select>
        {results.length > 0 && (
          <div style={{ display: "flex", border: `1px solid ${T.line}`, borderRadius: 8, overflow: "hidden" }}>
            {["list", "map"].map((v) => (
              <button
                key={v}
                onClick={() => setView(v)}
                style={{
                  padding: "10px 16px", fontSize: 14, fontWeight: 600, border: "none", cursor: "pointer",
                  background: view === v ? T.ink : T.card, color: view === v ? "#fff" : T.ink,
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

      {searched && results.length > 0 && (
        <p style={{ fontSize: 13.5, color: T.mutedSolid, margin: "0 0 12px" }}>
          {results.length < total
            ? `Showing ${results.length} of ${total.toLocaleString()} matching schools`
            : `${total.toLocaleString()} matching ${total === 1 ? "school" : "schools"}`}
        </p>
      )}

      {view === "map" && results.length > 0 && (
        <div style={{ marginBottom: 16 }}>
          <SchoolMap schools={results} />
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
                  display: "flex", justifyContent: "space-between", alignItems: "center",
                  background: T.card, border: `1px solid ${T.line}`, borderRadius: 10,
                  padding: "14px 18px", marginBottom: 10,
                }}
              >
                <div>
                  <div style={{ fontWeight: 600, fontSize: 15.5 }}>{r.name}</div>
                  <div style={{ fontSize: 13, color: T.mutedSolid }}>
                    {r.district_name}{r.city ? ` · ${r.city}, ${r.state}` : ""}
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
                width: "100%", padding: "12px 18px", fontSize: 14.5, fontWeight: 600,
                fontFamily: T.body, color: T.ink, background: T.card,
                border: `1px solid ${T.line}`, borderRadius: 10,
                cursor: loadingMore ? "default" : "pointer", opacity: loadingMore ? 0.6 : 1,
              }}
            >
              {loadingMore
                ? "Loading…"
                : `Show ${Math.min(PAGE_SIZE, total - results.length)} more`}
            </button>
          )}
        </div>
      )}
    </PageShell>
  );
}
