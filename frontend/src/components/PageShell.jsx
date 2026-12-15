import { Link } from "react-router-dom";
import { T } from "../styles/tokens.js";

// Only "/" is a client route (see App.jsx). The rest are pre-rendered HTML
// pages served by nginx, so they need a full page load: `external` renders a
// plain <a href> instead of a router <Link>, which would show a blank page.
const NAV_LINKS = [
  { to: "/", label: "Search" },
  { to: "/rankings", label: "Rankings", external: true },
  { to: "/guide/affordable-safe-schools", label: "Affordable & Safe Guide", external: true },
  { to: "/methodology", label: "How It Works", external: true },
];

const NAV_LINK_STYLE = { fontSize: 13.5, fontWeight: 600, color: T.ink, textDecoration: "none" };

export default function PageShell({ children, showBack = false }) {
  return (
    <div style={{ minHeight: "100vh", background: T.paper, fontFamily: T.body, color: T.ink }}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Zilla+Slab:wght@500;600;700&family=Public+Sans:wght@400;600;700&display=swap');
        @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
        table td, table th { padding: 8px 6px; }
        :focus-visible{outline:3px solid #1B2A2F;outline-offset:2px}
        .skip-link { position: absolute; left: -9999px; top: 8px; z-index: 2000; padding: 10px 14px; background: #fff; color: #1B2A2F; font-weight: 600; border-radius: 8px; }
        .skip-link:focus { left: 8px; }
      `}</style>
      <a href="#main" className="skip-link">
        Skip to main content
      </a>
      <nav
        aria-label="Main"
        style={{
          borderBottom: `1px solid ${T.line}`,
          background: T.card,
          padding: "14px 16px",
          display: "flex",
          gap: 20,
          flexWrap: "wrap",
          justifyContent: "center",
        }}
      >
        {NAV_LINKS.map((l) =>
          l.external ? (
            <a key={l.to} href={l.to} style={NAV_LINK_STYLE}>
              {l.label}
            </a>
          ) : (
            <Link key={l.to} to={l.to} style={NAV_LINK_STYLE}>
              {l.label}
            </Link>
          ),
        )}
      </nav>
      <main id="main" style={{ maxWidth: 780, margin: "0 auto", padding: "26px 16px 60px" }}>
        {showBack && (
          <Link to="/" style={{ fontSize: 13, color: T.mutedSolid, textDecoration: "none" }}>
            ← Back to search
          </Link>
        )}
        <div style={{ marginTop: showBack ? 12 : 0 }}>{children}</div>
      </main>
    </div>
  );
}
