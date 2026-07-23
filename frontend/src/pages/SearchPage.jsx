import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { T } from "../styles/tokens.js";
import { US_STATES } from "../constants.js";
import { searchSchools } from "../api.js";
import PageShell from "../components/PageShell.jsx";
import ScoreChip from "../components/ScoreChip.jsx";
import SchoolMap from "../components/SchoolMap.jsx";

export default function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [q, setQ] = useState(searchParams.get("q") || "");
  const [state, setState] = useState(searchParams.get("state") || "");
  const [results, setResults] = useState([]);
  const [searched, setSearched] = useState(false);
  const [view, setView] = useState("list"); // "list" | "map"

  useEffect(() => {
    if (!q.trim() && !state) {
      setResults([]);
      setSearched(false);
      return;
    }
    const handle = setTimeout(() => {
      searchSchools(q.trim(), state)
        .then((data) => {
          setResults(data.results);
          setSearched(true);
        })
        .catch(() => {
          setResults([]);
          setSearched(true);
        });
    }, 250);
    return () => clearTimeout(handle);
  }, [q, state]);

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
        </div>
      )}
    </PageShell>
  );
}
