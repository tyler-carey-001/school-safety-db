import { T } from "../styles/tokens.js";

export default function Seal({ grade, ok }) {
  const c = ok ? (grade === "A" ? T.safe : T.caution) : T.gray;
  return (
    <div
      aria-label={`Transparency grade ${grade}`}
      style={{
        width: 92,
        height: 92,
        borderRadius: "50%",
        border: `3px double ${c}`,
        color: c,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        transform: "rotate(-6deg)",
        flexShrink: 0,
      }}
    >
      <div style={{ fontFamily: T.display, fontSize: 40, fontWeight: 700, lineHeight: 1 }}>{grade}</div>
      <div style={{ fontFamily: T.body, fontSize: 8.5, letterSpacing: "0.14em", fontWeight: 700 }}>
        TRANSPARENCY
      </div>
    </div>
  );
}
