import { Routes, Route } from "react-router-dom";
import SearchPage from "./pages/SearchPage.jsx";
import SchoolReportPage from "./pages/SchoolReportPage.jsx";
import RankingsPage from "./pages/RankingsPage.jsx";
import AffordableSafePage from "./pages/AffordableSafePage.jsx";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<SearchPage />} />
      <Route path="/schools/:ncesId" element={<SchoolReportPage />} />
      <Route path="/rankings" element={<RankingsPage />} />
      <Route path="/guide/affordable-safe-schools" element={<AffordableSafePage />} />
    </Routes>
  );
}
