import { T, MIX_COLOR, MIX_LABEL } from "../styles/tokens.js";

const KEYS = ["serious", "moderate", "minor"];

// Whole-number labels that always add up to 100. Plain rounding can give 99 or
// 101 (1/1/1 rounds to 33 three times), so the leftover points go to the
// largest fractional parts; ties resolve in KEYS order. Same rule as
// mix_percents in pipeline/static_pages.py.
export function mixPercents(mix) {
  const keys = KEYS.filter((k) => mix[k]);
  const total = keys.reduce((sum, k) => sum + mix[k], 0);
  if (!total) return {};
  const out = {};
  keys.forEach((k) => (out[k] = Math.floor((100 * mix[k]) / total)));
  const leftover = 100 - keys.reduce((sum, k) => sum + out[k], 0);
  [...keys]
    .sort((a, b) => ((100 * mix[b]) % total) - ((100 * mix[a]) % total))
    .slice(0, leftover)
    .forEach((k) => (out[k] += 1));
  return out;
}

export default function MixBar({ mix }) {
  const total = mix.serious + mix.moderate + mix.minor;
  const percents = mixPercents(mix);
  if (!total)
    return (
      <div style={{ fontSize: 14, color: T.mutedSolid, fontStyle: "italic" }}>
        The school reported no incidents in any category.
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
              {percents[k]}%
            </div>
          ) : null,
        )}
      </div>
      <div style={{ display: "flex", gap: 18, marginTop: 10, flexWrap: "wrap" }}>
        {["serious", "moderate", "minor"]
          .filter((k) => mix[k])
          .map((k) => (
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
        Share of the {total.toLocaleString()} incident{total === 1 ? "" : "s"} this school reported.
        {total < 10 && " With so few incidents, one more or one fewer changes these percentages a lot."}
      </p>
    </div>
  );
}
