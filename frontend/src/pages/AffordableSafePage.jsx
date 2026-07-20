import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { T } from "../styles/tokens.js";
import { getAffordableSafe } from "../api.js";
import PageShell from "../components/PageShell.jsx";
import Card from "../components/Card.jsx";
import LeaderboardChart from "../components/LeaderboardChart.jsx";

const PRICE_BAND = 25;

export default function AffordableSafePage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    getAffordableSafe({ pricePercentileMax: PRICE_BAND, limit: 15 })
      .then(setData)
      .catch(() => setError(true));
  }, []);

  const results = data?.results || [];
  const top = results[0];
  const chartData = results.map((r) => ({ name: `${r.display_name}, ${r.state}`, value: r.percentile_rank }));

  return (
    <PageShell>
      <div style={{ fontSize: 11.5, letterSpacing: "0.16em", fontWeight: 700, color: T.mutedSolid, marginBottom: 8 }}>
        GUIDE
      </div>
      <h1 style={{ fontFamily: T.display, fontSize: 34, fontWeight: 700, margin: "0 0 8px", lineHeight: 1.15 }}>
        If I were buying a cheap home, here's where I'd look for safe schools
      </h1>
      <p style={{ fontSize: 14, color: T.mutedSolid, marginBottom: 4 }}>
        {data?.school_year ? `School year ${data.school_year} · ` : ""}
        Home values from Zillow's Home Value Index; safety scores from federal
        incident data (CRDC/NCES).
      </p>

      <div style={{ margin: "20px 0", fontSize: 15.5, lineHeight: 1.7 }}>
        <p>
          Every "best places to raise a family" list either ignores school
          safety or hand-waves it. This one doesn't guess — it starts from
          two real, public datasets and does one simple thing: among cities
          where the typical home price is in the <strong>cheapest {PRICE_BAND}%
          nationally</strong>, which ones have the safest-scoring schools?
        </p>
        <p>
          No blended score, no hidden weighting — just a price filter, then
          sorted by safety percentile. Cities without enough scored schools
          to trust a ranking are left out entirely rather than guessed at
          (see <Link to="/rankings" style={{ color: T.ink }}>the full rankings page</Link> for
          how that threshold works).
        </p>
      </div>

      {error && <p style={{ color: T.serious }}>Couldn't load this guide's data right now. Try again shortly.</p>}

      {!error && !data && <p style={{ color: T.mutedSolid }}>Loading real numbers…</p>}

      {top && (
        <section
          style={{
            background: T.card, border: `1px solid ${T.line}`, borderRadius: 10,
            borderTop: `5px solid ${T.safe}`, padding: "20px 22px", marginBottom: 20,
          }}
        >
          <div style={{ fontSize: 11, letterSpacing: "0.12em", fontWeight: 700, color: T.mutedSolid, marginBottom: 8 }}>
            TOP PICK RIGHT NOW
          </div>
          <p style={{ fontSize: 16, lineHeight: 1.6, margin: 0 }}>
            <strong>{top.display_name}, {top.state}</strong> — the typical home
            here runs about <strong>${Math.round(top.zhvi_latest).toLocaleString()}</strong>,
            well within the cheapest {PRICE_BAND}% of cities we have price data for,
            and its {top.n_scoreable.toLocaleString()} scored schools rank in the{" "}
            <strong>{Math.round(top.percentile_rank)}th percentile</strong> nationally
            for safety.
          </p>
          <Link
            to={`/?q=${encodeURIComponent(top.display_name)}&state=${top.state}`}
            style={{ fontSize: 13.5, color: T.ink, fontWeight: 600 }}
          >
            See its schools →
          </Link>
        </section>
      )}

      {chartData.length > 0 && (
        <Card title={`Cheapest ${PRICE_BAND}% of cities, ranked by school safety`} note="higher = safer">
          <LeaderboardChart data={chartData} color={T.safe} />
        </Card>
      )}

      {results.length > 0 && (
        <Card title="Full list">
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13.5 }}>
            <thead>
              <tr style={{ textAlign: "left", color: T.mutedSolid, fontSize: 11.5, letterSpacing: "0.08em" }}>
                <th>CITY</th><th>STATE</th>
                <th style={{ textAlign: "right" }}>TYPICAL HOME VALUE</th>
                <th style={{ textAlign: "right" }}>SAFETY PERCENTILE</th>
              </tr>
            </thead>
            <tbody>
              {results.map((r) => (
                <tr key={`${r.state}-${r.geo_key}`} style={{ borderTop: `1px solid ${T.line}` }}>
                  <td>
                    <Link
                      to={`/?q=${encodeURIComponent(r.display_name)}&state=${r.state}`}
                      style={{ color: T.ink, textDecoration: "none", fontWeight: 600 }}
                    >
                      {r.display_name}
                    </Link>
                  </td>
                  <td style={{ color: T.mutedSolid }}>{r.state}</td>
                  <td style={{ textAlign: "right" }}>${Math.round(r.zhvi_latest).toLocaleString()}</td>
                  <td style={{ textAlign: "right", fontWeight: 700, color: T.safe }}>
                    {Math.round(r.percentile_rank)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <footer style={{ fontSize: 12.5, color: T.mutedSolid, lineHeight: 1.6, padding: "6px 4px", marginTop: 10 }}>
        <strong style={{ color: T.ink }}>How this list is built.</strong> Home values are
        each city's latest Zillow Home Value Index (typical home in the 35th–65th
        percentile of that market). Safety percentiles are computed the same way as
        individual school scores — weighted toward serious, hard-to-hide incidents,
        never a raw average of pre-computed school scores. A city only appears here if
        it has at least a handful of scored schools; see the{" "}
        <Link to="/rankings" style={{ color: T.ink }}>rankings page</Link> for the full
        methodology and unfiltered results.
      </footer>
    </PageShell>
  );
}
