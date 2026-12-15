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

export default function PeerCompareChart({ data, highlightColor }) {
  return (
    <div style={{ height: 150 }}>
      <ResponsiveContainer>
        <BarChart data={data} layout="vertical" margin={{ left: 8, right: 34, top: 4, bottom: 0 }}>
          <CartesianGrid horizontal={false} stroke={T.line} />
          <XAxis
            type="number"
            tick={{ fontSize: 12, fill: T.mutedSolid }}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            type="category"
            dataKey="name"
            width={92}
            tick={{ fontSize: 12.5, fill: T.ink }}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip cursor={{ fill: "#00000008" }} formatter={(v) => [`${v} per 1,000`, ""]} separator="" />
          <Bar
            dataKey="value"
            radius={[0, 4, 4, 0]}
            barSize={20}
            fill={T.ink}
            shape={(p) => {
              const fill = p.payload.name === "This school" ? highlightColor : "#C9D3CE";
              return (
                <rect x={p.x} y={p.y} width={Math.max(p.width, 2)} height={p.height} rx={4} fill={fill} />
              );
            }}
          >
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
