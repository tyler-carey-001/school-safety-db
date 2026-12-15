import { T, scoreColor } from "../styles/tokens.js";

export default function ScoreChip({ score, scoreable }) {
  const c = scoreColor(scoreable ? score : null);
  return (
    <div
      style={{
        fontFamily: T.display,
        fontWeight: 700,
        fontSize: 20,
        color: c,
        border: `2px solid ${c}`,
        borderRadius: 8,
        padding: "4px 12px",
        minWidth: 44,
        textAlign: "center",
        flexShrink: 0,
      }}
    >
      {scoreable ? score : "—"}
    </div>
  );
}
