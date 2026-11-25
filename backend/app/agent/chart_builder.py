"""Deterministic Recharts ChartSpec builder from structured product_lca_metrics rows."""

from typing import Any

from app.agent.schemas import ChartDataset, ChartSpec


def build_chart_spec_from_lca(
    lca_rows: list[dict[str, Any]],
    *,
    metric_focus: str = "total_co2e",
) -> ChartSpec | None:
    """Transform deterministic SQL LCA rows into a validated Recharts ChartSpec."""
    if not lca_rows:
        return None

    labels = [f"{row['model_name']} ({row['storage_gb']}GB)" for row in lca_rows]

    if metric_focus == "lifecycle":
        has_pct = any(row.get("production_pct") is not None for row in lca_rows)
        unit = "%" if has_pct else "kg CO2e"
        suffix = "_pct" if has_pct else "_co2e_kg"
        datasets = [
            ChartDataset(
                label="Production",
                data=[float(row.get(f"production{suffix}") or 0.0) for row in lca_rows],
            ),
            ChartDataset(
                label="Transport",
                data=[float(row.get(f"transport{suffix}") or 0.0) for row in lca_rows],
            ),
            ChartDataset(
                label="Use / Charging",
                data=[float(row.get(f"use{suffix}") or 0.0) for row in lca_rows],
            ),
            ChartDataset(
                label="End-of-Life",
                data=[float(row.get(f"end_of_life{suffix}") or 0.0) for row in lca_rows],
            ),
        ]
        return ChartSpec(
            chart_type="stacked_bar",
            title="iPhone Lifecycle Emissions Breakdown",
            unit=unit,
            labels=labels,
            datasets=datasets,
        )

    if metric_focus == "recycled":
        datasets = [
            ChartDataset(
                label="Total Recycled",
                data=[float(row.get("recycled_total_pct") or 0.0) for row in lca_rows],
            ),
            ChartDataset(
                label="Recycled Aluminum",
                data=[float(row.get("recycled_aluminum_pct") or 0.0) for row in lca_rows],
            ),
            ChartDataset(
                label="Recycled Cobalt",
                data=[float(row.get("recycled_cobalt_pct") or 0.0) for row in lca_rows],
            ),
            ChartDataset(
                label="Recycled Lithium",
                data=[float(row.get("recycled_lithium_pct") or 0.0) for row in lca_rows],
            ),
            ChartDataset(
                label="Recycled Rare Earths",
                data=[float(row.get("recycled_rare_earths_pct") or 0.0) for row in lca_rows],
            ),
        ]
        return ChartSpec(
            chart_type="grouped_bar",
            title="iPhone Recycled Material Share",
            unit="%",
            labels=labels,
            datasets=datasets,
        )

    if metric_focus == "packaging" and any(
        row.get("fiber_packaging_pct") is not None for row in lca_rows
    ):
        return ChartSpec(
            chart_type="bar",
            title="iPhone Fiber-Based Packaging Share",
            unit="%",
            labels=labels,
            datasets=[
                ChartDataset(
                    label="Fiber-Based Packaging (%)",
                    data=[float(row.get("fiber_packaging_pct") or 0.0) for row in lca_rows],
                )
            ],
        )

    return ChartSpec(
        chart_type="bar",
        title="iPhone Total Carbon Footprint Comparison",
        unit="kg CO2e",
        labels=labels,
        datasets=[
            ChartDataset(
                label="Total Carbon Footprint (kg CO2e)",
                data=[float(row.get("total_co2e_kg") or 0.0) for row in lca_rows],
            )
        ],
    )
