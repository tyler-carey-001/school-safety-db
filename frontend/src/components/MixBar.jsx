import { T, MIX_COLOR, MIX_LABEL } from "../styles/tokens.js";

export default function MixBar({ mix }) {
  const total = mix.serious + mix.moderate + mix.minor;
  if (!total)
    return (
      <div style={{ fontSize: 14, color: T.mutedSolid, fontStyle: "italic" }}>
        No incidents reported in any category.
      </div>
    );
  return (
    <div>
      <div
        style={{
          display: "flex",
          height: 34,
          borderRadius: 6,
          overflow: "hidden",
          border: `1px solid ${T.line}`,
        }}
      >
        {["serious", "moderate", "minor"].map((k) =>
          mix[k] ? (
            <div
              key={k}
              style={{
                width: `${(100 * mix[k]) / total}%`,
                minWidth: 26,
                background: MIX_COLOR[k],
                color: "#fff",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: 12.5,
                fontWeight: 700,
                fontFamily: T.body,
              }}
            >
              {Math.round((100 * mix[k]) / total)}%
            </div>
          ) : null,
        )}
      </div>
      <div style={{ display: "flex", gap: 18, marginTop: 10, flexWrap: "wrap" }}>
        {["serious", "moderate", "minor"].map((k) => (
          <div
            key={k}
            style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, color: T.ink }}
          >
            <span
              style={{
                width: 10,
                height: 10,
                borderRadius: 2,
                background: MIX_COLOR[k],
                display: "inline-block",
              }}
            />
            {MIX_LABEL[k]} · {mix[k]}
          </div>
        ))}
      </div>
      <p style={{ fontSize: 12.5, color: T.mutedSolid, margin: "10px 0 0" }}>
        Schools that report diligently report everything — which pushes the serious share <em>down</em>. A low
        serious share alongside a full report is the healthiest pattern.
      </p>
    </div>
  );
}
