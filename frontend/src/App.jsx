import { Routes, Route } from "react-router-dom";
import SearchPage from "./pages/SearchPage.jsx";
import SchoolReportPage from "./pages/SchoolReportPage.jsx";
import AffordableSafePage from "./pages/AffordableSafePage.jsx";

// /rankings is deliberately NOT a client route. pipeline/seo_pages.py
// pre-renders rankings.html and the per-level/per-state pages, and nginx's
// `try_files $uri $uri.html` serves those — a React route here would be dead
// code that never renders in production, which is exactly how the school-page
// map bug happened (see CLAUDE.md, "Crawlability").
export default function App() {
  return (
    <Routes>
      <Route path="/" element={<SearchPage />} />
      <Route path="/schools/:ncesId" element={<SchoolReportPage />} />
      <Route path="/guide/affordable-safe-schools" element={<AffordableSafePage />} />
    </Routes>
  );
}
