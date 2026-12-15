// Extracted from files/school-safety-page.jsx's `const T = {...}` design tokens.
export const T = {
  paper: "#F1F4F2",
  card: "#FFFFFF",
  ink: "#1B2A2F",
  muted: "#66757280",
  mutedSolid: "#5F706C",
  line: "#DDE5E1",
  safe: "#157F63",
  caution: "#8A5A00",
  serious: "#A93A3A",
  gray: "#6B7772",
  display: "'Zilla Slab', 'Rockwell', Georgia, serif",
  body: "'Public Sans', -apple-system, 'Segoe UI', sans-serif",
};

export const scoreColor = (s) => (s == null ? T.gray : s >= 70 ? T.safe : s >= 45 ? T.caution : T.serious);

export const MIX_COLOR = { serious: T.serious, moderate: T.caution, minor: T.safe };
export const MIX_LABEL = {
  serious: "Serious (violent or police-involved)",
  moderate: "Moderate",
  minor: "Minor / conduct",
};
