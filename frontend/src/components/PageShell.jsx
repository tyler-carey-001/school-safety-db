import { Link } from "react-router-dom";
import { T } from "../styles/tokens.js";

const NAV_LINKS = [
  { to: "/", label: "Search" },
  { to: "/rankings", label: "Rankings" },
  { to: "/guide/affordable-safe-schools", label: "Affordable & Safe Guide" },
];

export default function PageShell({ children, showBack = false }) {
  return (
    <div style={{ minHeight: "100vh", background: T.paper, fontFamily: T.body, color: T.ink }}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Zilla+Slab:wght@500;600;700&family=Public+Sans:wght@400;600;700&display=swap');
        @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
        table td, table th { padding: 8px 6px; }
      `}</style>
      <nav
        style={{
          borderBottom: `1px solid ${T.line}`,
          background: T.card,
          padding: "14px 16px",
          display: "flex",
          gap: 20,
          justifyContent: "center",
        }}
      >
        {NAV_LINKS.map((l) => (
          <Link
            key={l.to}
            to={l.to}
            style={{ fontSize: 13.5, fontWeight: 600, color: T.ink, textDecoration: "none" }}
          >
            {l.label}
          </Link>
        ))}
      </nav>
      <div style={{ maxWidth: 780, margin: "0 auto", padding: "26px 16px 60px" }}>
        {showBack && (
          <Link to="/" style={{ fontSize: 13, color: T.mutedSolid, textDecoration: "none" }}>
            ← Back to search
          </Link>
        )}
        <div style={{ marginTop: showBack ? 12 : 0 }}>{children}</div>
      </div>
    </div>
  );
}
