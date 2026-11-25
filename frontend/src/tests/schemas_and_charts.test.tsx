import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ChartRenderer } from "../components/ChartRenderer";
import { buildModelColorMap, modelNameFromLabel } from "../components/chartColors";
import { parseChartSpec } from "../types/schemas";

describe("Zod ChartSpec Validation & ChartRenderer", () => {
  it("accepts valid bar and stacked_bar ChartSpecs", () => {
    const valid = parseChartSpec({
      chart_type: "stacked_bar",
      title: "Lifecycle Breakdown",
      unit: "%",
      labels: ["iPhone 16 (128GB)", "iPhone 17 (256GB)"],
      datasets: [
        { label: "Production", data: [80, 78] },
        { label: "Use", data: [16, 18] },
      ],
    });
    expect(valid).not.toBeNull();
    expect(valid?.chart_type).toBe("stacked_bar");
  });

  it("rejects mismatched dataset lengths, invalid chart types, and non-numeric XSS payloads", () => {
    expect(
      parseChartSpec({
        chart_type: "bar",
        title: "Bad Length",
        unit: "kg",
        labels: ["A", "B"],
        datasets: [{ label: "CO2e", data: [55] }],
      })
    ).toBeNull();

    expect(
      parseChartSpec({
        chart_type: "pie_3d_hack",
        title: "Unknown",
        unit: "kg",
        labels: ["A"],
        datasets: [{ label: "CO2e", data: [55] }],
      })
    ).toBeNull();

    expect(
      parseChartSpec({
        chart_type: "bar",
        title: "<script>alert(1)</script>",
        unit: "kg",
        labels: ["A"],
        datasets: [{ label: "CO2e", data: ["<img onerror=alert(1)>"] }],
      })
    ).toBeNull();
  });

  it("renders valid chart title/unit and safe fallback for invalid spec", () => {
    const { rerender } = render(
      <ChartRenderer
        spec={{
          chart_type: "bar",
          title: "Carbon Comparison",
          unit: "kg CO2e",
          labels: ["iPhone 16 (128GB)", "iPhone 17 (256GB)"],
          datasets: [{ label: "Total CO2e", data: [56, 54] }],
        }}
      />
    );
    expect(screen.getByText("Carbon Comparison")).toBeInTheDocument();
    expect(screen.getByText("kg CO2e")).toBeInTheDocument();

    rerender(<ChartRenderer spec={{ invalid: true }} />);
    expect(
      screen.getByText("Chart data could not be validated against the visualization schema.")
    ).toBeInTheDocument();
  });

  it("assigns one stable distinct color per iPhone model across storage tiers", () => {
    expect(modelNameFromLabel("iPhone 17 (512GB)")).toBe("iPhone 17");
    expect(modelNameFromLabel("iPhone Duo (2048GB)")).toBe("iPhone Duo");

    const colors = buildModelColorMap([
      "iPhone 17 (256GB)",
      "iPhone 17 (512GB)",
      "iPhone 17e (256GB)",
      "iPhone Duo (1024GB)",
      "iPhone Duo (2048GB)",
    ]);
    expect(Array.from(colors.keys())).toEqual(["iPhone 17", "iPhone 17e", "iPhone Duo"]);
    expect(new Set(colors.values()).size).toBe(3);
  });
});
