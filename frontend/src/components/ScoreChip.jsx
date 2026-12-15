import { T, scoreColor } from "../styles/tokens.js";

export default function ScoreChip({ score, scoreable: flagged }) {
  // A scoreable flag with no number gets the same "No score" treatment as an
  // unscoreable school; an empty chip would read as a rendering glitch.
  const scoreable = Boolean(flagged) && score !== null && score !== undefined;
  const c = scoreColor(scoreable ? score : null);
  const shown = scoreable ? Math.round(score) : null;
  return (
    <div
      role="img"
      aria-label={scoreable ? `Safety score ${shown} out of 100` : "No score: not enough data"}
      style={{
        fontFamily: T.display,
        fontWeight: 700,
        fontSize: scoreable ? 20 : 12,
        lineHeight: scoreable ? undefined : "24px",
        whiteSpace: "nowrap",
        color: c,
        border: `2px solid ${c}`,
        borderRadius: 8,
        padding: "4px 12px",
        minWidth: 44,
        textAlign: "center",
        flexShrink: 0,
      }}
    >
      {scoreable ? shown : "No score"}
    </div>
  );
}
