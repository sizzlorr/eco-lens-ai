"""Deterministic Recharts ChartSpec builder from structured product_lca_metrics rows."""

from typing import Any

from app.agent.schemas import ChartDataset, ChartSpec

_SINGLE_PHASE_META: dict[str, tuple[str, str, str]] = {
    "production": ("production", "iPhone Production Emissions Comparison", "Production Emissions"),
    "transport": (
        "transport",
        "iPhone Transportation Emissions Comparison",
        "Transportation Emissions",
    ),
    "use": (
        "use",
        "iPhone Use-Phase Charging Emissions Comparison",
        "Use / Charging Emissions",
    ),
    "end_of_life": (
        "end_of_life",
        "iPhone End-of-Life Emissions Comparison",
        "End-of-Life Emissions",
    ),
}
_STORAGE_SUFFIX: dict[str, str] = {
    "max": " (Max Storage)",
    "min": " (Base Storage)",
    "all": "",
}


def _select_rows_by_storage(
    lca_rows: list[dict[str, Any]],
    storage_selection: str,
) -> list[dict[str, Any]]:
    """Filter LCA rows to max or min storage tier per model while preserving model order."""
    if storage_selection not in {"max", "min"}:
        return lca_rows

    chosen: dict[str, dict[str, Any]] = {}
    for row in lca_rows:
        model_name = str(row.get("model_name") or "")
        storage_val = int(row.get("storage_gb") or 0)
        existing = chosen.get(model_name)
        if existing is None:
            chosen[model_name] = row
            continue
        existing_storage = int(existing.get("storage_gb") or 0)
        if (storage_selection == "max" and storage_val > existing_storage) or (
            storage_selection == "min" and storage_val < existing_storage
        ):
            chosen[model_name] = row
    return list(chosen.values())


def _format_labels(rows: list[dict[str, Any]]) -> list[str]:
    return [f"{row['model_name']} ({row['storage_gb']}GB)" for row in rows]


def _build_single_phase_chart(
    rows: list[dict[str, Any]],
    *,
    metric_focus: str,
    title_suffix: str,
) -> ChartSpec | None:
    prefix, base_title, dataset_label = _SINGLE_PHASE_META[metric_focus]
    kg_key = f"{prefix}_co2e_kg"
    pct_key = f"{prefix}_pct"

    usable_rows = [
        row
        for row in rows
        if row.get(kg_key) is not None
        or (row.get(pct_key) is not None and row.get("total_co2e_kg") is not None)
    ]
    if not usable_rows:
        return None

    has_any_kg = any(row.get(kg_key) is not None for row in usable_rows)
    all_have_pct = all(row.get(pct_key) is not None for row in usable_rows)

    if not has_any_kg and all_have_pct:
        unit = "%"
        values = [round(float(row[pct_key]), 2) for row in usable_rows]
    else:
        unit = "kg CO2e"
        values = []
        filtered_rows: list[dict[str, Any]] = []
        for row in usable_rows:
            raw_kg = row.get(kg_key)
            if raw_kg is not None:
                values.append(round(float(raw_kg), 2))
                filtered_rows.append(row)
            elif row.get(pct_key) is not None and row.get("total_co2e_kg") is not None:
                derived_kg = float(row["total_co2e_kg"]) * float(row[pct_key]) / 100.0
                values.append(round(derived_kg, 2))
                filtered_rows.append(row)
        usable_rows = filtered_rows
        if not usable_rows:
            return None

    return ChartSpec(
        chart_type="bar",
        title=f"{base_title}{title_suffix}",
        unit=unit,
        labels=_format_labels(usable_rows),
        datasets=[ChartDataset(label=f"{dataset_label} ({unit})", data=values)],
    )


def build_chart_spec_from_lca(
    lca_rows: list[dict[str, Any]],
    *,
    metric_focus: str = "total_co2e",
    storage_selection: str = "all",
) -> ChartSpec | None:
    """Transform deterministic SQL LCA rows into a validated Recharts ChartSpec."""
    if not lca_rows:
        return None

    selected_rows = _select_rows_by_storage(lca_rows, storage_selection)
    if not selected_rows:
        return None
    title_suffix = _STORAGE_SUFFIX.get(storage_selection, "")

    if metric_focus in _SINGLE_PHASE_META:
        return _build_single_phase_chart(
            selected_rows,
            metric_focus=metric_focus,
            title_suffix=title_suffix,
        )

    if metric_focus == "lifecycle":
        pct_rows = [
            row
            for row in selected_rows
            if any(
                row.get(k) is not None
                for k in ("production_pct", "transport_pct", "use_pct", "end_of_life_pct")
            )
        ]
        kg_rows = [
            row
            for row in selected_rows
            if any(
                row.get(k) is not None
                for k in (
                    "production_co2e_kg",
                    "transport_co2e_kg",
                    "use_co2e_kg",
                    "end_of_life_co2e_kg",
                )
            )
        ]
        if pct_rows:
            target_rows = pct_rows
            unit = "%"
            suffix = "_pct"
        elif kg_rows:
            target_rows = kg_rows
            unit = "kg CO2e"
            suffix = "_co2e_kg"
        else:
            return None

        return ChartSpec(
            chart_type="stacked_bar",
            title=f"iPhone Lifecycle Emissions Breakdown{title_suffix}",
            unit=unit,
            labels=_format_labels(target_rows),
            datasets=[
                ChartDataset(
                    label="Production",
                    data=[float(row.get(f"production{suffix}") or 0.0) for row in target_rows],
                ),
                ChartDataset(
                    label="Transport",
                    data=[float(row.get(f"transport{suffix}") or 0.0) for row in target_rows],
                ),
                ChartDataset(
                    label="Use / Charging",
                    data=[float(row.get(f"use{suffix}") or 0.0) for row in target_rows],
                ),
                ChartDataset(
                    label="End-of-Life",
                    data=[float(row.get(f"end_of_life{suffix}") or 0.0) for row in target_rows],
                ),
            ],
        )

    if metric_focus == "recycled":
        recycled_rows = [
            row
            for row in selected_rows
            if any(
                row.get(k) is not None
                for k in (
                    "recycled_total_pct",
                    "recycled_aluminum_pct",
                    "recycled_cobalt_pct",
                    "recycled_lithium_pct",
                    "recycled_rare_earths_pct",
                )
            )
        ]
        if not recycled_rows:
            return None
        return ChartSpec(
            chart_type="grouped_bar",
            title=f"iPhone Recycled Material Share{title_suffix}",
            unit="%",
            labels=_format_labels(recycled_rows),
            datasets=[
                ChartDataset(
                    label="Total Recycled",
                    data=[float(row.get("recycled_total_pct") or 0.0) for row in recycled_rows],
                ),
                ChartDataset(
                    label="Recycled Aluminum",
                    data=[float(row.get("recycled_aluminum_pct") or 0.0) for row in recycled_rows],
                ),
                ChartDataset(
                    label="Recycled Cobalt",
                    data=[float(row.get("recycled_cobalt_pct") or 0.0) for row in recycled_rows],
                ),
                ChartDataset(
                    label="Recycled Lithium",
                    data=[float(row.get("recycled_lithium_pct") or 0.0) for row in recycled_rows],
                ),
                ChartDataset(
                    label="Recycled Rare Earths",
                    data=[
                        float(row.get("recycled_rare_earths_pct") or 0.0) for row in recycled_rows
                    ],
                ),
            ],
        )

    if metric_focus == "packaging":
        packaging_rows = [
            row for row in selected_rows if row.get("fiber_packaging_pct") is not None
        ]
        if not packaging_rows:
            return None
        return ChartSpec(
            chart_type="bar",
            title=f"iPhone Fiber-Based Packaging Share{title_suffix}",
            unit="%",
            labels=_format_labels(packaging_rows),
            datasets=[
                ChartDataset(
                    label="Fiber-Based Packaging (%)",
                    data=[float(row["fiber_packaging_pct"]) for row in packaging_rows],
                )
            ],
        )

    return ChartSpec(
        chart_type="bar",
        title=f"iPhone Total Carbon Footprint Comparison{title_suffix}",
        unit="kg CO2e",
        labels=_format_labels(selected_rows),
        datasets=[
            ChartDataset(
                label="Total Carbon Footprint (kg CO2e)",
                data=[float(row.get("total_co2e_kg") or 0.0) for row in selected_rows],
            )
        ],
    )
