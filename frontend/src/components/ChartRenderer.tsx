import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { parseChartSpec } from "../types/schemas";

const ECO_PALETTE = ["#059669", "#0284C7", "#0D9488", "#D97706", "#6366F1"];

interface ChartRendererProps {
  spec: unknown;
}

export function ChartRenderer({ spec }: ChartRendererProps) {
  const validated = parseChartSpec(spec);

  if (!validated) {
    return (
      <div className="surface-content mt-3 rounded-2xl p-3 text-xs text-[var(--text-secondary)]">
        Chart data could not be validated against the visualization schema.
      </div>
    );
  }

  const rows = validated.labels.map((label, idx) => {
    const row: Record<string, string | number> = { name: label };
    for (const ds of validated.datasets) {
      row[ds.label] = ds.data[idx] ?? 0;
    }
    return row;
  });

  return (
    <div className="surface-content mt-3 rounded-2xl p-4" data-testid="recharts-container">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <h4 className="text-sm font-semibold text-[var(--text-primary)]">{validated.title}</h4>
        <span className="font-mono-tabular rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-eco)]">
          {validated.unit}
        </span>
      </div>

      <div className="h-60 w-full min-w-0">
        <ResponsiveContainer width="100%" height="100%">
          {validated.chart_type === "line" ? (
            <LineChart data={rows} margin={{ top: 6, right: 12, left: 0, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.28)" />
              <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#475569" }} />
              <YAxis tick={{ fontSize: 11, fill: "#475569" }} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "rgba(255,255,255,0.96)",
                  borderRadius: "14px",
                  border: "1px solid rgba(148,163,184,0.3)",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "11px" }} />
              {validated.datasets.map((ds, idx) => (
                <Line
                  key={ds.label}
                  type="monotone"
                  dataKey={ds.label}
                  stroke={ECO_PALETTE[idx % ECO_PALETTE.length]}
                  strokeWidth={2.2}
                  dot={{ r: 3.5 }}
                />
              ))}
            </LineChart>
          ) : (
            <BarChart data={rows} margin={{ top: 6, right: 12, left: 0, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.28)" />
              <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#475569" }} />
              <YAxis tick={{ fontSize: 11, fill: "#475569" }} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "rgba(255,255,255,0.96)",
                  borderRadius: "14px",
                  border: "1px solid rgba(148,163,184,0.3)",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "11px" }} />
              {validated.datasets.map((ds, idx) => (
                <Bar
                  key={ds.label}
                  dataKey={ds.label}
                  stackId={validated.chart_type === "stacked_bar" ? "lifecycle" : undefined}
                  fill={ECO_PALETTE[idx % ECO_PALETTE.length]}
                  radius={validated.chart_type === "stacked_bar" ? [0, 0, 0, 0] : [6, 6, 0, 0]}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
