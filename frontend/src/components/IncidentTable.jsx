import { T, MIX_COLOR, MIX_LABEL } from "../styles/tokens.js";

export default function IncidentTable({ rows }) {
  // Categories this source doesn't collect show up with count=null — the
  // prototype's mock data never had these, so filter them out here rather
  // than showing a confusing "null" in the table.
  const visible = rows.filter((r) => r.count !== null && r.count !== undefined);

  if (!visible.length) {
    return (
      <div style={{ fontSize: 14, color: T.mutedSolid, fontStyle: "italic" }}>
        No incident categories reported for this school year.
      </div>
    );
  }

  return (
    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13.5 }}>
      <thead>
        <tr style={{ textAlign: "left", color: T.mutedSolid, fontSize: 11.5, letterSpacing: "0.08em" }}>
          <th>CATEGORY</th>
          <th style={{ textAlign: "right" }}>COUNT</th>
          <th style={{ textAlign: "right" }}>TIER</th>
        </tr>
      </thead>
      <tbody>
        {visible.map((r) => (
          <tr key={r.label} style={{ borderTop: `1px solid ${T.line}` }}>
            <td>{r.label}</td>
            <td style={{ textAlign: "right", fontWeight: 600 }}>{r.count}</td>
            <td style={{ textAlign: "right" }}>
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
                {MIX_LABEL[r.tier]?.split(" ")[0]}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
