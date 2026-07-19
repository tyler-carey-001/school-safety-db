import { Routes, Route } from "react-router-dom";
import SearchPage from "./pages/SearchPage.jsx";
import SchoolReportPage from "./pages/SchoolReportPage.jsx";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<SearchPage />} />
      <Route path="/schools/:ncesId" element={<SchoolReportPage />} />
    </Routes>
  );
}
