import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { T, scoreColor } from "../styles/tokens.js";
import Card from "../components/Card.jsx";
import Seal from "../components/Seal.jsx";
import MixBar from "../components/MixBar.jsx";
import TrendChart from "../components/TrendChart.jsx";
import IncidentTable from "../components/IncidentTable.jsx";
import PageShell from "../components/PageShell.jsx";
import SchoolMap from "../components/SchoolMap.jsx";
import ScoreChip from "../components/ScoreChip.jsx";
import { getSchool } from "../api.js";

// Every string below is mirrored by hand in pipeline/static_pages.py, which is
// what production serves for a direct load of /schools/{id}. Change both.
const MIN_ENROLLMENT = 25;
const NO_SCORE_NOT_UNSAFE = "No score does not mean the school is unsafe.";
const SEAL_CAPTION =
  "rates how complete this school's federal incident report is. It is not a grade for safety or teaching.";
const PER_K_NOTE =
  "Rates are adjusted for school size: a small school's rate is pulled toward the rate of similar-sized schools, so it can be above zero even when no serious incidents were reported. Averages cover scored schools only.";
const PER_K_NOTE_UNSCORED =
  "This school's own rate is not shown because its record is too thin to compare. Averages cover scored schools only.";
const CRDC_URL = "https://civilrightsdata.ed.gov/";

// Must stay in step with VIRTUAL_SCORED_NOTE in pipeline/static_pages.py.
const VIRTUAL_SCORED_NOTE =
  "This looks like an online school. With no campus, a low incident rate says little about safety.";

export function scoreMeaning(score) {
  const n = Math.round(score);
  if (n < 1) return "In the lowest 1% of scored U.S. schools on reported incidents. Higher is better.";
  if (n > 99) return "In the top 1% of scored U.S. schools on reported incidents. Higher is better.";
  return `Better than ${n} of every 100 scored U.S. schools on reported incidents. Higher is better.`;
}

export function noScoreDetail(s) {
  const g = s.transparency_grade;
  let detail;
  if ((g === "D" || g === "E") && s.expected_incidents) {
    detail = `Even low-reporting schools of this size and grade range report about ${Math.round(s.expected_incidents).toLocaleString()} incidents in a year. This school reported far fewer. We cannot tell from the data whether that was a quiet year or an incomplete report, so we give no score.`;
  } else if (g === "C") {
    detail =
      "This school reported almost no incidents. For a school this size that can be true. But it does not show that the school is safe, so we give no score.";
  } else if (g === "A" || g === "B") {
    detail = `This school has fewer than ${MIN_ENROLLMENT} students on record. With so few students, one incident would change the rate too much to score fairly.`;
  } else {
    detail = "This school's record doesn't cover enough of the federal categories to support a score.";
  }
  return `${detail} ${NO_SCORE_NOT_UNSAFE} Many schools have no score for the same reason.`;
}

const scoreLabel = {
  fontSize: 11,
  letterSpacing: "0.12em",
  fontWeight: 700,
  color: T.mutedSolid,
  marginTop: 4,
};
const link = { color: T.ink };
const small = { fontSize: 12.5, color: T.mutedSolid, margin: "10px 0 0" };

// Plain HTML bars with the number printed, same as the static page: readable
// by screen readers and translators, which the old SVG chart was not.
function PerKBars({ data }) {
  const max = Math.max(...data.map((p) => p.value)) || 1;
  return data.map((p) => (
    <div key={p.name} style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
      <div style={{ minWidth: 110, fontSize: 12.5, color: T.mutedSolid }}>{p.name}</div>
      <div style={{ flex: 1, background: "#EEF1EF", borderRadius: 4, overflow: "hidden" }}>
        <div style={{ width: `${Math.round((100 * p.value) / max)}%`, background: T.ink, height: 18 }} />
      </div>
      <div style={{ minWidth: 50, textAlign: "right", fontSize: 12.5, fontWeight: 600 }}>{p.value}</div>
    </div>
  ));
}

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

  useEffect(() => {
    if (school?.name) document.title = `${school.name} | School Safety Index`;
  }, [school?.name]);

  if (status === "loading") {
    return (
      <PageShell showBack>
        <p style={{ color: T.mutedSolid }}>Loading…</p>
      </PageShell>
    );
  }
  if (status === "not-found") {
    return (
      <PageShell showBack>
        <p style={{ color: T.mutedSolid }}>
          We don&apos;t have this school in our data yet. <Link to="/">Back to search</Link>.
        </p>
      </PageShell>
    );
  }
  if (status === "error") {
    return (
      <PageShell showBack>
        <p style={{ color: T.serious }}>Something went wrong loading this report. Try again shortly.</p>
      </PageShell>
    );
  }

  const s = school;
  const c = scoreColor(s.scoreable ? s.safety_score : null);
  const hasRecord = Boolean(s.transparency_grade || s.rows.length);
  const perK = s.scoreable ? s.perK : s.perK.filter((p) => p.name !== "This school");
  const nSerious = s.mix.serious;
  const isVirtual = (s.flags || "").includes("virtual_school");

  const trendData = s.trend.map((t) => ({ yr: t.school_year, v: t.serious_per_1k }));

  return (
    <PageShell showBack>
      <div
        style={{
          fontSize: 11.5,
          letterSpacing: "0.16em",
          fontWeight: 700,
          color: T.mutedSolid,
          marginBottom: 18,
        }}
      >
        SCHOOL SAFETY REPORT · {s.school_year || "no data yet"}
      </div>

      <h1
        style={{ fontFamily: T.display, fontSize: 34, fontWeight: 700, margin: "0 0 4px", lineHeight: 1.15 }}
      >
        {s.name}
      </h1>
      <div style={{ fontSize: 14, color: T.mutedSolid, marginBottom: 18 }}>
        {s.district_name} · Grades {s.grade_low}–{s.grade_high}
        {s.enrollment ? ` · ${s.enrollment.toLocaleString()} students` : ""}
        {s.city ? ` · ${s.city}, ${s.state}` : ""}
      </div>

      <section
        style={{
          background: T.card,
          borderRadius: 10,
          marginBottom: 14,
          border: `1px solid ${T.line}`,
          borderTop: `5px solid ${c}`,
          padding: "22px 22px 20px",
          display: "flex",
          gap: 22,
          alignItems: "center",
          flexWrap: "wrap",
        }}
      >
        <div style={{ flexShrink: 0 }}>
          {s.scoreable ? (
            <>
              <div style={{ fontFamily: T.display, fontSize: 64, fontWeight: 700, lineHeight: 1, color: c }}>
                {Math.round(s.safety_score)}
              </div>
              <div style={scoreLabel}>SAFETY SCORE</div>
              <div style={{ fontSize: 12.5, marginTop: 6, maxWidth: 190, lineHeight: 1.4 }}>
                {scoreMeaning(s.safety_score)}
              </div>
            </>
          ) : (
            <>
              <div
                style={{ fontFamily: T.display, fontSize: 34, fontWeight: 700, lineHeight: 1.1, color: c }}
              >
                No score
              </div>
              <div style={scoreLabel}>NOT ENOUGH DATA</div>
            </>
          )}
        </div>
        {s.transparency_grade && <Seal grade={s.transparency_grade} ok={s.scoreable} />}
        <div style={{ flex: "1 1 260px" }}>
          <p style={{ fontSize: 14.5, lineHeight: 1.55, margin: 0 }}>{s.verdict}</p>
          {s.school_year && (
            <p style={{ ...small, marginTop: 8 }}>
              Based on the {s.school_year} school year, the latest federal data. Nothing after that year is
              included.
            </p>
          )}
        </div>
        {s.transparency_grade && (
          <p
            style={{
              flex: "1 1 100%",
              fontSize: 12.5,
              color: T.mutedSolid,
              margin: 0,
              borderTop: `1px solid ${T.line}`,
              paddingTop: 12,
            }}
          >
            <strong style={{ color: T.ink }}>Reporting grade {s.transparency_grade}</strong> (also called the
            transparency grade) {SEAL_CAPTION}{" "}
            <a href="/methodology" style={link}>
              How grades work
            </a>
          </p>
        )}
      </section>

      {s.scoreable && isVirtual && (
        <div
          style={{
            background: "#EEF1EF",
            border: `1px dashed ${T.gray}`,
            borderRadius: 10,
            padding: "14px 18px",
            marginBottom: 14,
            fontSize: 13.5,
            color: T.ink,
          }}
        >
          {VIRTUAL_SCORED_NOTE}
        </div>
      )}

      {!s.scoreable && hasRecord && (
        <div
          style={{
            background: "#EEF1EF",
            border: `1px dashed ${T.gray}`,
            borderRadius: 10,
            padding: "14px 18px",
            marginBottom: 14,
            fontSize: 13.5,
            color: T.ink,
          }}
        >
          {/* Must stay in step with no_score_detail() in pipeline/static_pages.py. */}
          <strong>Why no score?</strong> {noScoreDetail(s)}
          {isVirtual && (
            <em>
              {" "}
              This looks like a fully-virtual school. With no physical campus a zero-incident report is
              expected, and this flag is very likely a false positive — see{" "}
              <a href="/limitations" style={link}>
                limitations
              </a>
              .
            </em>
          )}
        </div>
      )}

      {s.latitude != null && s.longitude != null && (
        <Card title="Location">
          <SchoolMap schools={[s]} height={260} />
        </Card>
      )}

      {hasRecord && (
        <Card title="What kind of incidents?">
          <MixBar mix={s.mix} />
        </Card>
      )}

      {hasRecord && perK.length > 0 && (
        <Card title="Serious incidents per 1,000 students">
          <div style={{ marginTop: 8 }}>
            <PerKBars data={perK} />
          </div>
          <p style={small}>
            {s.scoreable
              ? `${PER_K_NOTE} This school reported ${nSerious.toLocaleString()} serious incident${nSerious === 1 ? "" : "s"}${s.enrollment ? ` among ${s.enrollment.toLocaleString()} students.` : "."}`
              : PER_K_NOTE_UNSCORED}
          </p>
        </Card>
      )}

      {hasRecord && (
        <Card title="Trend" note="serious incidents per 1,000 · CRDC years">
          <TrendChart data={trendData} color={c} />
        </Card>
      )}

      {hasRecord && (
        <Card title="Reported incidents" note={s.school_year ? `school year ${s.school_year}` : undefined}>
          <IncidentTable rows={s.rows} />
        </Card>
      )}

      <Card title="Questions to ask the school">
        <p style={{ fontSize: 13.5, margin: "8px 0" }}>
          This page shows only what the school reported to the federal government. The principal or district
          office can tell you more.
        </p>
        <ul style={{ fontSize: 13.5, margin: "0 0 10px", paddingLeft: 20, lineHeight: 1.6 }}>
          <li>
            What did this school report to the federal Civil Rights Data Collection
            {s.school_year ? ` for ${s.school_year}` : ""}?
          </li>
          <li>How are fights, threats and bullying recorded at this school?</li>
          <li>Where can I see this year&apos;s discipline numbers?</li>
        </ul>
        <p style={{ fontSize: 13, margin: 0 }}>
          <a href={CRDC_URL} rel="noopener" style={{ fontWeight: 600, color: T.ink }}>
            Look up the federal record at civilrightsdata.ed.gov
          </a>
        </p>
      </Card>

      {s.peers?.length > 0 && (
        <Card title="Other schools in this district">
          {s.district_rank && s.district_rank.total > 1 && (
            <p style={{ fontSize: 13.5, margin: "8px 0 12px", color: T.mutedSolid }}>
              {s.name} {s.district_rank.tied ? "is tied for" : "ranks"}{" "}
              <strong style={{ color: T.ink }}>
                #{s.district_rank.rank} of {s.district_rank.total}
              </strong>{" "}
              schools with a score in this district. All grade levels are ranked together, and schools with no
              score are not ranked.
            </p>
          )}
          <p style={{ ...small, margin: "0 0 8px" }}>
            The highest-scoring schools in the district are listed first.
          </p>
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13.5 }}>
              <thead>
                <tr
                  style={{ textAlign: "left", color: T.mutedSolid, fontSize: 11.5, letterSpacing: "0.08em" }}
                >
                  <th scope="col">SCHOOL</th>
                  <th scope="col">GRADE LEVELS</th>
                  <th scope="col" style={{ textAlign: "right" }}>
                    SAFETY SCORE
                  </th>
                  <th scope="col" style={{ textAlign: "right" }}>
                    REPORTING GRADE
                  </th>
                </tr>
              </thead>
              <tbody>
                {s.peers.map((p) => (
                  <tr key={p.nces_school_id} style={{ borderTop: `1px solid ${T.line}` }}>
                    <td>
                      <Link
                        to={`/schools/${p.nces_school_id}`}
                        style={{ fontWeight: 600, textDecoration: "none", color: T.ink }}
                      >
                        {p.name}
                      </Link>
                    </td>
                    <td style={{ color: T.mutedSolid, fontSize: 12.5 }}>
                      {p.grade_low && p.grade_high ? `${p.grade_low}–${p.grade_high}` : ""}
                    </td>
                    <td style={{ textAlign: "right" }}>
                      <div style={{ display: "inline-block" }}>
                        <ScoreChip score={p.safety_score} scoreable={Boolean(p.scoreable)} />
                      </div>
                    </td>
                    <td style={{ textAlign: "right", fontWeight: 600 }}>{p.transparency_grade || ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <footer style={{ fontSize: 12.5, color: T.mutedSolid, lineHeight: 1.6, padding: "6px 4px" }}>
        <strong style={{ color: T.ink }}>
          <a href="/methodology" style={link}>
            How we score
          </a>{" "}
          ·{" "}
          <a href="/limitations" style={link}>
            Limitations
          </a>
          .
        </strong>{" "}
        Scores weight serious, hard-to-hide incidents (weapons, assaults, arrests, law-enforcement referrals)
        most heavily, normalize per 1,000 students, and shrink small-school rates toward the rate of
        similar-sized schools. The reporting (transparency) grade is separate: it measures whether a
        school&apos;s own reporting supports any claim about its safety, judged against ~1,500 schools of the
        same size and grade range nationally. We publish no score at all for a record that doesn&apos;t.
        Sources: U.S. Dept. of Education Civil Rights Data Collection, NCES Common Core of Data. Data reflects
        what schools reported and may undercount actual incidents.
      </footer>
    </PageShell>
  );
}
