import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { T, scoreColor } from "../styles/tokens.js";
import { US_STATES } from "../constants.js";
import { getRankings } from "../api.js";
import PageShell from "../components/PageShell.jsx";
import Card from "../components/Card.jsx";
import LeaderboardChart from "../components/LeaderboardChart.jsx";

const LEVELS = [
  { value: "city", label: "Cities" },
  { value: "district", label: "Districts" },
  { value: "state", label: "States" },
];

export default function RankingsPage() {
  const [level, setLevel] = useState("city");
  const [state, setState] = useState("");
  const [order, setOrder] = useState("safest");
  const [data, setData] = useState(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    setData(null);
    setError(false);
    getRankings({ level, state, order, limit: 50 })
      .then(setData)
      .catch(() => setError(true));
  }, [level, state, order]);

  const results = data?.results || [];
  const chartData = results.slice(0, 15).map((r) => ({ name: r.display_name, value: r.percentile_rank }));

  return (
    <PageShell>
      <div style={{ fontSize: 11.5, letterSpacing: "0.16em", fontWeight: 700, color: T.mutedSolid, marginBottom: 8 }}>
        SAFETY RANKINGS {data?.school_year ? `· ${data.school_year}` : ""}
      </div>
      <h1 style={{ fontFamily: T.display, fontSize: 34, fontWeight: 700, margin: "0 0 8px" }}>
        Where are the safest schools?
      </h1>
      <p style={{ fontSize: 14, color: T.mutedSolid, marginBottom: 20, lineHeight: 1.5 }}>
        Ranked by percentile within {level === "state" ? "the nation" : `${level}s nationwide`} —
        only {level === "state" ? "states" : level + "s"} with enough scored schools to trust the
        number are shown; small-sample areas are left off rather than guessed at.
      </p>

      <div style={{ display: "flex", gap: 10, marginBottom: 22, flexWrap: "wrap" }}>
        <select
          value={level}
          onChange={(e) => setLevel(e.target.value)}
          style={{ padding: "10px 14px", fontSize: 14, border: `1px solid ${T.line}`, borderRadius: 8, background: T.card }}
        >
          {LEVELS.map((l) => (
            <option key={l.value} value={l.value}>{l.label}</option>
          ))}
        </select>
        <select
          value={state}
          onChange={(e) => setState(e.target.value)}
          style={{ padding: "10px 14px", fontSize: 14, border: `1px solid ${T.line}`, borderRadius: 8, background: T.card }}
        >
          {US_STATES.map((s) => (
            <option key={s || "any"} value={s}>{s || "All states"}</option>
          ))}
        </select>
        <select
          value={order}
          onChange={(e) => setOrder(e.target.value)}
          style={{ padding: "10px 14px", fontSize: 14, border: `1px solid ${T.line}`, borderRadius: 8, background: T.card }}
        >
          <option value="safest">Safest first</option>
          <option value="least_safe">Least safe first</option>
        </select>
      </div>

      {error && <p style={{ color: T.serious }}>Couldn't load rankings. Try again shortly.</p>}
      {!error && data && results.length === 0 && (
        <p style={{ color: T.mutedSolid }}>No {level}s with enough scored schools for this filter yet.</p>
      )}

      {chartData.length > 0 && (
        <Card title="Top 15" note={order === "safest" ? "highest safety percentile" : "lowest safety percentile"}>
          <LeaderboardChart data={chartData} color={T.safe} />
        </Card>
      )}

      {results.length > 0 && (
        <Card title="Full list">
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13.5 }}>
            <thead>
              <tr style={{ textAlign: "left", color: T.mutedSolid, fontSize: 11.5, letterSpacing: "0.08em" }}>
                <th>#</th><th>NAME</th><th>STATE</th>
                <th style={{ textAlign: "right" }}>SCORED SCHOOLS</th>
                <th style={{ textAlign: "right" }}>PERCENTILE</th>
              </tr>
            </thead>
            <tbody>
              {results.map((r) => (
                <tr key={`${r.state}-${r.geo_key}`} style={{ borderTop: `1px solid ${T.line}` }}>
                  <td>{r.rank}</td>
                  <td>
                    <Link
                      to={`/?q=${encodeURIComponent(r.display_name)}&state=${r.state}`}
                      style={{ color: T.ink, textDecoration: "none", fontWeight: 600 }}
                    >
                      {r.display_name}
                    </Link>
                  </td>
                  <td style={{ color: T.mutedSolid }}>{r.state}</td>
                  <td style={{ textAlign: "right" }}>{r.n_scoreable.toLocaleString()}</td>
                  <td style={{ textAlign: "right", fontWeight: 700, color: scoreColor(r.percentile_rank) }}>
                    {Math.round(r.percentile_rank)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </PageShell>
  );
}
