"""End-to-end MITRE Synthea EHR clinical care-gap warehouse & cockpit pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from ehrmart.analytics import build_readout_snapshot, build_warehouse, save_snapshot
from ehrmart.charts import generate_all_charts


def run_pipeline(base_dir: Path | None = None) -> Dict[str, Any]:
    """Execute the Synthea EHR warehouse SQL, exports, snapshot, and chart generation."""
    root = base_dir or Path(__file__).resolve().parent.parent
    raw_dir = root / "data" / "raw"
    export_dir = root / "data" / "export"
    images_dir = root / "images"
    db_path = root / "data" / "synthea_ehrmart.duckdb"
    sql_path = root / "sql" / "prep_synthea_episodes.sql"
    snapshot_path = root / "assets" / "readout_snapshot.json"

    raw_dir.mkdir(parents=True, exist_ok=True)
    export_dir.mkdir(parents=True, exist_ok=True)
    raw_keep = raw_dir / ".gitkeep"
    if not raw_keep.exists():
        raw_keep.write_text("", encoding="utf-8")

    warehouse = build_warehouse(raw_dir=raw_dir, db_path=db_path, sql_path=sql_path)
    episodes_df = warehouse["episodes_df"]
    patient_df = warehouse["patient_df"]
    lod_df = warehouse["lod_df"]
    source_mode = warehouse["source_mode"]

    # Export clinical episode grain & summary extracts for Tableau Public & desktop handoff
    episodes_df.to_csv(export_dir / "synthea_clinical_episodes.csv", index=False)
    patient_df.to_csv(export_dir / "patient_cohort_summary.csv", index=False)
    lod_df.to_csv(export_dir / "payer_condition_lod_benchmarks.csv", index=False)

    snapshot = build_readout_snapshot(
        episodes_df=episodes_df,
        patient_df=patient_df,
        lod_df=lod_df,
        source_mode=source_mode,
    )
    save_snapshot(snapshot, snapshot_path)

    chart_paths = generate_all_charts(
        snapshot=snapshot,
        patient_df=patient_df,
        lod_df=lod_df,
        images_dir=images_dir,
    )

    return {
        "source_mode": source_mode,
        "snapshot": snapshot,
        "chart_paths": [str(p) for p in chart_paths],
        "exports": [
            str(export_dir / "synthea_clinical_episodes.csv"),
            str(export_dir / "patient_cohort_summary.csv"),
            str(export_dir / "payer_condition_lod_benchmarks.csv"),
        ],
    }


if __name__ == "__main__":
    result = run_pipeline()
    cs = result["snapshot"]["cohort_summary"]
    sim = result["snapshot"]["default_capacity_simulation"]
    print(
        f"Synthea EHR pipeline complete ({result['source_mode']}): "
        f"{cs['unique_patients']:,} patients, {cs['total_encounters']:,} encounters | "
        f"Nested LOD HbA1c={cs['patient_nested_uncontrolled_hba1c_pct']}% vs "
        f"Naive={cs['naive_encounter_uncontrolled_hba1c_pct']}% "
        f"(+{cs['overall_hba1c_naive_distortion_pp']} pp) | "
        f"Default Sim (18 calls/day, Deciles 9-10): {sim['projected_er_visits_avoided']} ER avoided, "
        f"${sim['projected_payer_cost_savings_usd']:,.0f} saved"
    )
