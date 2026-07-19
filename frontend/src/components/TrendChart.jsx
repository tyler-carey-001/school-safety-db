import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer,
} from "recharts";
import { T } from "../styles/tokens.js";

// Known V1 limitation: only one CRDC collection year is loaded initially, so
// most schools will have a single trend point. A real line needs >= 2 points
// to be meaningful — show a placeholder instead of a flat/misleading line.
export default function TrendChart({ data, color }) {
  if (!data || data.length < 2) {
    return (
      <div style={{ fontSize: 13, color: T.mutedSolid, fontStyle: "italic", padding: "8px 0" }}>
        Trend available after another CRDC collection year is loaded — only
        one year of data exists for this school so far.
      </div>
    );
  }
  return (
    <div style={{ height: 130 }}>
      <ResponsiveContainer>
        <LineChart data={data} margin={{ left: 0, right: 16, top: 8, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke={T.line} />
          <XAxis dataKey="yr" tick={{ fontSize: 12, fill: T.mutedSolid }} axisLine={false} tickLine={false} />
          <YAxis width={28} tick={{ fontSize: 11, fill: T.mutedSolid }} axisLine={false} tickLine={false} />
          <Tooltip formatter={(v) => [`${v} per 1,000`, ""]} separator="" />
          <Line type="monotone" dataKey="v" stroke={color} strokeWidth={2.5} dot={{ r: 4, fill: color }} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
