import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  LabelList,
} from "recharts";
import { T } from "../styles/tokens.js";

// Top-N ranked leaderboard bar chart — same recharts skeleton as
// the old peer-comparison chart, but every bar is uniformly `color` (no single
// "This school" entry to highlight; every row here is a ranked entry).
export default function LeaderboardChart({ data, color }) {
  return (
    <div style={{ height: 30 * data.length + 20 }}>
      <ResponsiveContainer>
        <BarChart data={data} layout="vertical" margin={{ left: 8, right: 34, top: 4, bottom: 0 }}>
          <CartesianGrid horizontal={false} stroke={T.line} />
          <XAxis
            type="number"
            domain={[0, 100]}
            tick={{ fontSize: 12, fill: T.mutedSolid }}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            type="category"
            dataKey="name"
            width={140}
            tick={{ fontSize: 12.5, fill: T.ink }}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip cursor={{ fill: "#00000008" }} formatter={(v) => [`${v} percentile`, ""]} separator="" />
          <Bar dataKey="value" radius={[0, 4, 4, 0]} barSize={18} fill={color}>
            <LabelList
              dataKey="value"
              position="right"
              style={{ fontSize: 12, fill: T.ink, fontWeight: 600 }}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
