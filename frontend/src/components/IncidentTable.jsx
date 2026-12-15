import { T, MIX_COLOR, MIX_LABEL } from "../styles/tokens.js";

// Must stay in step with INCIDENT_TABLE_NOTE in pipeline/static_pages.py.
export const INCIDENT_TABLE_NOTE =
  "These are the counts the school reported to the federal government. A 0 means the school reported none. It does not confirm that none happened. \u201cNo figure\u201d means the federal data has no number for that category.";

const hasCount = (r) => r.count !== null && r.count !== undefined;

export default function IncidentTable({ rows }) {
  // A category with no count is shown in grey as "no figure" rather than
  // dropped: a blank is not a zero, and a parent should see which were blank.
  if (!rows.some(hasCount)) {
    return (
      <div style={{ fontSize: 14, color: T.mutedSolid, fontStyle: "italic" }}>
        No incident categories reported for this school year.
      </div>
    );
  }

  return (
    <>
      <p style={{ fontSize: 12.5, color: T.mutedSolid, margin: "0 0 10px" }}>{INCIDENT_TABLE_NOTE}</p>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13.5 }}>
        <thead>
          <tr style={{ textAlign: "left", color: T.mutedSolid, fontSize: 11.5, letterSpacing: "0.08em" }}>
            <th scope="col">TYPE OF INCIDENT</th>
            <th scope="col" style={{ textAlign: "right" }}>
              REPORTED BY SCHOOL
            </th>
            <th scope="col" style={{ textAlign: "right" }}>
              SEVERITY
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.code ?? `${r.label}-${i}`} style={{ borderTop: `1px solid ${T.line}` }}>
              <th scope="row" style={{ textAlign: "left", fontWeight: 400 }}>
                {r.label}
              </th>
              {hasCount(r) ? (
                <td style={{ textAlign: "right", fontWeight: 600 }}>{r.count.toLocaleString()}</td>
              ) : (
                <td style={{ textAlign: "right", color: T.mutedSolid, fontStyle: "italic" }}>no figure</td>
              )}
              <td style={{ textAlign: "right" }}>
                {MIX_LABEL[r.tier] && (
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 700,
                      color: "#fff",
                      background: MIX_COLOR[r.tier],
                      borderRadius: 4,
                      padding: "2px 7px",
                    }}
                  >
                    {MIX_LABEL[r.tier].split(" ")[0]}
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
