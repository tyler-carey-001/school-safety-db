import { T } from "../styles/tokens.js";

export default function Card({ title, note, children }) {
  return (
    <section
      style={{
        background: T.card,
        border: `1px solid ${T.line}`,
        borderRadius: 10,
        padding: "20px 22px",
        marginBottom: 14,
      }}
    >
      {title && (
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "baseline",
            marginBottom: 4,
          }}
        >
          <h2 style={{ fontFamily: T.display, fontSize: 19, fontWeight: 600, margin: 0, color: T.ink }}>
            {title}
          </h2>
          {note && <span style={{ fontSize: 12, color: T.mutedSolid }}>{note}</span>}
        </div>
      )}
      {children}
    </section>
  );
}
