import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { T, scoreColor } from "../styles/tokens.js";
import Card from "../components/Card.jsx";
import Seal from "../components/Seal.jsx";
import MixBar from "../components/MixBar.jsx";
import PeerCompareChart from "../components/PeerCompareChart.jsx";
import TrendChart from "../components/TrendChart.jsx";
import IncidentTable from "../components/IncidentTable.jsx";
import { getSchool } from "../api.js";

export default function SchoolReportPage() {
  const { ncesId } = useParams();
  const [school, setSchool] = useState(null);
  const [status, setStatus] = useState("loading"); // loading | ready | not-found | error

  useEffect(() => {
    let cancelled = false;
    setStatus("loading");
    getSchool(ncesId)
      .then((data) => {
        if (cancelled) return;
        setSchool(data);
        setStatus("ready");
      })
      .catch((err) => {
        if (cancelled) return;
        setStatus(err.status === 404 ? "not-found" : "error");
      });
    return () => {
      cancelled = true;
    };
  }, [ncesId]);

  if (status === "loading") {
    return <PageShell><p style={{ color: T.mutedSolid }}>Loading…</p></PageShell>;
  }
  if (status === "not-found") {
    return (
      <PageShell>
        <p style={{ color: T.mutedSolid }}>
          We don't have this school in our data yet. <Link to="/">Back to search</Link>.
        </p>
      </PageShell>
    );
  }
  if (status === "error") {
    return (
      <PageShell>
        <p style={{ color: T.serious }}>Something went wrong loading this report. Try again shortly.</p>
      </PageShell>
    );
  }

  const s = school;
  const c = scoreColor(s.safety_score);
  const trendData = s.trend.map((t) => ({ yr: t.school_year, v: t.serious_per_1k }));

  return (
    <PageShell>
      <div style={{ fontSize: 11.5, letterSpacing: "0.16em", fontWeight: 700, color: T.mutedSolid, marginBottom: 18 }}>
        SCHOOL SAFETY REPORT · {s.school_year || "no data yet"}
      </div>

      <h1 style={{ fontFamily: T.display, fontSize: 34, fontWeight: 700, margin: "0 0 4px", lineHeight: 1.15 }}>
        {s.name}
      </h1>
      <div style={{ fontSize: 14, color: T.mutedSolid, marginBottom: 18 }}>
        {s.district_name} · Grades {s.grade_low}–{s.grade_high}
        {s.enrollment ? ` · ${s.enrollment.toLocaleString()} students` : ""}
        {s.city ? ` · ${s.city}, ${s.state}` : ""}
      </div>

      <section
        style={{
          background: T.card, borderRadius: 10, marginBottom: 14,
          border: `1px solid ${T.line}`, borderTop: `5px solid ${c}`,
          padding: "22px 22px 20px",
          display: "flex", gap: 22, alignItems: "center", flexWrap: "wrap",
        }}
      >
        <div style={{ flexShrink: 0 }}>
          <div style={{ fontFamily: T.display, fontSize: 64, fontWeight: 700, lineHeight: 1, color: c }}>
            {s.scoreable ? s.safety_score : "—"}
          </div>
          <div style={{ fontSize: 11, letterSpacing: "0.12em", fontWeight: 700, color: T.mutedSolid, marginTop: 4 }}>
            {s.scoreable ? "SAFETY SCORE / 100" : "INSUFFICIENT DATA"}
          </div>
        </div>
        {s.transparency_grade && <Seal grade={s.transparency_grade} ok={s.scoreable} />}
        <p style={{ flex: "1 1 260px", fontSize: 14.5, lineHeight: 1.55, margin: 0 }}>
          {s.verdict}
        </p>
      </section>

      {!s.scoreable && (
        <div
          style={{
            background: "#EEF1EF", border: `1px dashed ${T.gray}`, borderRadius: 10,
            padding: "14px 18px", marginBottom: 14, fontSize: 13.5, color: T.ink,
          }}
        >
          <strong>Why no score?</strong> We never grade a non-reporter as "safe."
          When a school reports far less than similar peers, we withhold the
          score and flag the data instead.
        </div>
      )}

      <Card title="What kind of incidents?" note="severity mix, all reported incidents">
        <MixBar mix={s.mix} />
      </Card>

      {s.perK.length > 0 && (
        <Card title="Serious incidents per 1,000 students" note="vs. district & state">
          <PeerCompareChart data={s.perK} highlightColor={c} />
        </Card>
      )}

      <Card title="Trend" note="serious incidents per 1,000 · CRDC years">
        <TrendChart data={trendData} color={c} />
      </Card>

      <Card title="Reported incidents" note={s.school_year ? `school year ${s.school_year}` : undefined}>
        <IncidentTable rows={s.rows} />
      </Card>

      <footer style={{ fontSize: 12.5, color: T.mutedSolid, lineHeight: 1.6, padding: "6px 4px" }}>
        <strong style={{ color: T.ink }}>How we score.</strong> Scores weight serious,
        hard-to-hide incidents (weapons, assaults, arrests, law-enforcement referrals)
        most heavily, normalize per 1,000 students, and shrink small-school rates toward
        district averages. The transparency grade is separate: it measures reporting
        completeness, and statistically implausible zero-reports get flagged, not rewarded.
        Sources: U.S. Dept. of Education Civil Rights Data Collection, NCES
        Common Core of Data. Data reflects what schools reported and may undercount actual incidents.
      </footer>
    </PageShell>
  );
}

function PageShell({ children }) {
  return (
    <div style={{ minHeight: "100vh", background: T.paper, fontFamily: T.body, color: T.ink }}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Zilla+Slab:wght@500;600;700&family=Public+Sans:wght@400;600;700&display=swap');
        @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
        table td, table th { padding: 8px 6px; }
      `}</style>
      <div style={{ maxWidth: 780, margin: "0 auto", padding: "26px 16px 60px" }}>
        <Link to="/" style={{ fontSize: 13, color: T.mutedSolid, textDecoration: "none" }}>
          ← Back to search
        </Link>
        <div style={{ marginTop: 12 }}>{children}</div>
      </div>
    </div>
  );
}
