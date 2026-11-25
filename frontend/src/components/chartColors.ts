// Distinct, accessible colors for series and per-model bars (light theme).
export const CHART_PALETTE = [
  "#059669", // emerald
  "#0284C7", // sky
  "#D97706", // amber
  "#7C3AED", // violet
  "#DB2777", // pink
  "#0D9488", // teal
  "#DC2626", // red
  "#4F46E5", // indigo
  "#65A30D", // lime
  "#475569", // slate
];

/** Strip a trailing storage tier such as " (512GB)" to get the iPhone model name. */
export function modelNameFromLabel(label: string): string {
  const stripped = label.replace(/\s*\([^)]*\)\s*$/, "").trim();
  return stripped || label;
}

/** Assign a stable palette color to each distinct model, in order of first appearance. */
export function buildModelColorMap(labels: string[]): Map<string, string> {
  const map = new Map<string, string>();
  for (const label of labels) {
    const model = modelNameFromLabel(label);
    if (!map.has(model)) {
      map.set(model, CHART_PALETTE[map.size % CHART_PALETTE.length]);
    }
  }
  return map;
}
