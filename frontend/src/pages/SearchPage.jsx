import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { T, scoreColor } from "../styles/tokens.js";
import { searchSchools } from "../api.js";

const US_STATES = [
  "", "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA",
  "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM",
  "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA",
  "WV", "WI", "WY",
];

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [state, setState] = useState("");
  const [results, setResults] = useState([]);
  const [searched, setSearched] = useState(false);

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

  return (
    <div style={{ minHeight: "100vh", background: T.paper, fontFamily: T.body, color: T.ink }}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Zilla+Slab:wght@500;600;700&family=Public+Sans:wght@400;600;700&display=swap');
      `}</style>
      <div style={{ maxWidth: 780, margin: "0 auto", padding: "40px 16px 60px" }}>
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
        </div>

        {searched && results.length === 0 && (
          <p style={{ color: T.mutedSolid }}>No schools matched that search yet.</p>
        )}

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
      </div>
    </div>
  );
}

function ScoreChip({ score, scoreable }) {
  const c = scoreColor(scoreable ? score : null);
  return (
    <div
      style={{
        fontFamily: T.display, fontWeight: 700, fontSize: 20, color: c,
        border: `2px solid ${c}`, borderRadius: 8, padding: "4px 12px", minWidth: 44,
        textAlign: "center", flexShrink: 0,
      }}
    >
      {scoreable ? score : "—"}
    </div>
  );
}
