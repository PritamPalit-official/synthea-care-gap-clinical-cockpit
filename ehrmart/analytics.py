"""DuckDB clinical warehouse execution, nested Tableau LOD verification, and Care-Coordinator Simulator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import duckdb
import pandas as pd

from ehrmart.generator import load_or_generate_synthea


def build_warehouse(
    raw_dir: Path,
    db_path: Path,
    sql_path: Path,
    n_patients: int = 6500,
    n_encounters: int = 60000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Load/generate Synthea tables, run DuckDB SQL model, and return mart DataFrames."""
    tables, source_mode = load_or_generate_synthea(
        raw_dir=raw_dir,
        n_patients=n_patients,
        n_encounters=n_encounters,
        seed=seed,
    )

    if db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(db_path))
    try:
        for name, df in tables.items():
            con.register(f"df_{name}", df)
            con.execute(f"CREATE OR REPLACE TABLE raw_{name} AS SELECT * FROM df_{name}")

        sql_script = sql_path.read_text(encoding="utf-8")
        con.execute(sql_script)

        episodes_df = con.execute("SELECT * FROM clinical_episodes").df()
        patient_df = con.execute("SELECT * FROM patient_cohort_summary").df()
        lod_df = con.execute("SELECT * FROM payer_condition_lod_benchmarks").df()
    finally:
        con.close()

    return {
        "source_mode": source_mode,
        "episodes_df": episodes_df,
        "patient_df": patient_df,
        "lod_df": lod_df,
        "raw_counts": {k: int(len(v)) for k, v in tables.items()},
    }


def compute_nested_lod_benchmarks(episodes_df: pd.DataFrame) -> pd.DataFrame:
    """Replicate Tableau nested LOD vs naive encounter average in Pandas.

    Tableau Nested LOD:
        {FIXED [Payer_Name], [Condition_Code] : AVG({INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag])})}
    """
    pat_slice = (
        episodes_df.groupby(["payer_name", "condition_code", "condition_name", "patient_id"], as_index=False)
        .agg(
            pat_max_hba1c_flag=("uncontrolled_hba1c_flag", "max"),
            pat_max_bp_flag=("uncontrolled_bp_flag", "max"),
            pat_med_gap_flag=("med_adherence_gap_flag", "max"),
            pat_encounters=("encounter_id", "count"),
        )
    )
    nested = (
        pat_slice.groupby(["payer_name", "condition_code", "condition_name"], as_index=False)
        .agg(
            unique_patients=("patient_id", "nunique"),
            nested_lod_hba1c_pct=("pat_max_hba1c_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            nested_lod_bp_pct=("pat_max_bp_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            patient_med_gap_pct=("pat_med_gap_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            avg_visits_per_patient=("pat_encounters", lambda s: round(float(s.mean()), 2)),
        )
    )
    naive = (
        episodes_df.groupby(["payer_name", "condition_code"], as_index=False)
        .agg(
            total_encounters=("encounter_id", "count"),
            naive_encounter_hba1c_pct=("uncontrolled_hba1c_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            naive_encounter_bp_pct=("uncontrolled_bp_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            er_visit_rate_pct=("er_visit_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            total_er_visits=("er_visit_flag", "sum"),
        )
    )
    merged = nested.merge(naive, on=["payer_name", "condition_code"], how="inner")
    merged["hba1c_naive_distortion_pp"] = (
        merged["naive_encounter_hba1c_pct"] - merged["nested_lod_hba1c_pct"]
    ).round(2)
    merged["bp_naive_distortion_pp"] = (
        merged["naive_encounter_bp_pct"] - merged["nested_lod_bp_pct"]
    ).round(2)
    return merged.sort_values(["payer_name", "condition_code"]).reset_index(drop=True)


def simulate_care_coordinator_capacity(
    patient_df: pd.DataFrame,
    outreach_calls_per_nurse_day: int = 18,
    target_min_decile: int = 9,
    nurse_fte: int = 4,
    working_days_per_year: int = 250,
    calls_per_engaged_patient: float = 10.0,
    er_reduction_effectiveness: float = 0.28,
) -> Dict[str, Any]:
    """Simulate annual nurse outreach capacity, ER visits avoided, and payer cost savings.

    Nurses triage eligible patients (patient_risk_decile >= target_min_decile) in
    strict descending risk order so higher-acuity deciles are engaged first.
    """
    if outreach_calls_per_nurse_day < 1:
        raise ValueError("outreach_calls_per_nurse_day must be >= 1")
    if not (1 <= target_min_decile <= 10):
        raise ValueError("target_min_decile must be between 1 and 10")

    total_er_visits = float(patient_df["er_visit_count"].sum())
    total_er_cost = float(patient_df["er_claim_cost_usd"].sum())
    mean_er_cost_usd = (total_er_cost / total_er_visits) if total_er_visits > 0 else 2350.0

    eligible = (
        patient_df[patient_df["patient_risk_decile"] >= target_min_decile]
        .sort_values(["patient_risk_decile", "patient_risk_score", "patient_id"], ascending=[False, False, True])
        .reset_index(drop=True)
    )
    annual_call_capacity = int(outreach_calls_per_nurse_day * nurse_fte * working_days_per_year)
    max_reachable = int(annual_call_capacity // calls_per_engaged_patient)
    patients_engaged = min(len(eligible), max_reachable)

    engaged = eligible.iloc[:patients_engaged]
    calls_used = int(round(patients_engaged * calls_per_engaged_patient))
    utilization_pct = (
        round(min(100.0, (calls_used / annual_call_capacity) * 100.0), 1)
        if annual_call_capacity > 0
        else 0.0
    )

    baseline_er_in_engaged = float(engaged["er_visit_count"].sum())
    projected_er_visits_avoided = round(baseline_er_in_engaged * er_reduction_effectiveness, 1)
    projected_payer_cost_savings_usd = round(projected_er_visits_avoided * mean_er_cost_usd, 2)
    er_avoided_per_100_calls = (
        round((projected_er_visits_avoided / calls_used) * 100.0, 2) if calls_used > 0 else 0.0
    )

    return {
        "outreach_calls_per_nurse_day": int(outreach_calls_per_nurse_day),
        "target_min_decile": int(target_min_decile),
        "target_cohort_label": f"Deciles {target_min_decile}-10 (Top {(11 - target_min_decile) * 10}%)",
        "nurse_fte": int(nurse_fte),
        "working_days_per_year": int(working_days_per_year),
        "annual_outreach_call_capacity": annual_call_capacity,
        "eligible_high_risk_patients": int(len(eligible)),
        "patients_engaged": int(patients_engaged),
        "calls_utilized": calls_used,
        "capacity_utilization_pct": utilization_pct,
        "mean_er_visit_cost_usd": round(mean_er_cost_usd, 2),
        "baseline_er_visits_engaged": int(baseline_er_in_engaged),
        "projected_er_visits_avoided": projected_er_visits_avoided,
        "projected_payer_cost_savings_usd": projected_payer_cost_savings_usd,
        "er_visits_avoided_per_100_calls": er_avoided_per_100_calls,
    }


def build_readout_snapshot(
    episodes_df: pd.DataFrame,
    patient_df: pd.DataFrame,
    lod_df: pd.DataFrame,
    source_mode: str,
    contract_audit: Dict[str, Any] | None = None,
    psi_monitor: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Compute verified KPI, LOD distortion, decile, contract audit, PSI, and simulator snapshot."""
    overall_pat_hba1c = round(float(patient_df["patient_uncontrolled_hba1c_flag"].mean()) * 100.0, 2)
    overall_enc_hba1c = round(float(episodes_df["uncontrolled_hba1c_flag"].mean()) * 100.0, 2)
    overall_pat_bp = round(float(patient_df["patient_uncontrolled_bp_flag"].mean()) * 100.0, 2)
    overall_enc_bp = round(float(episodes_df["uncontrolled_bp_flag"].mean()) * 100.0, 2)
    overall_med_gap = round(float(patient_df["patient_med_adherence_gap_flag"].mean()) * 100.0, 2)
    overall_prev_gap = round(float(patient_df["patient_preventive_gap_flag"].mean()) * 100.0, 2)

    # Payer-level summary (patient-deduplicated vs naive encounter)
    payer_pat = (
        episodes_df.groupby(["payer_name", "patient_id"], as_index=False)
        .agg(
            pat_hba1c=("uncontrolled_hba1c_flag", "max"),
            pat_bp=("uncontrolled_bp_flag", "max"),
            pat_med_gap=("med_adherence_gap_flag", "max"),
            pat_er=("er_visit_flag", "sum"),
            pat_visits=("encounter_id", "count"),
        )
        .groupby("payer_name", as_index=False)
        .agg(
            unique_patients=("patient_id", "nunique"),
            nested_hba1c_pct=("pat_hba1c", lambda s: round(float(s.mean()) * 100.0, 2)),
            nested_bp_pct=("pat_bp", lambda s: round(float(s.mean()) * 100.0, 2)),
            med_gap_pct=("pat_med_gap", lambda s: round(float(s.mean()) * 100.0, 2)),
            avg_visits_per_patient=("pat_visits", lambda s: round(float(s.mean()), 2)),
        )
    )
    payer_enc = (
        episodes_df.groupby("payer_name", as_index=False)
        .agg(
            total_encounters=("encounter_id", "count"),
            naive_hba1c_pct=("uncontrolled_hba1c_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            naive_bp_pct=("uncontrolled_bp_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            er_rate_pct=("er_visit_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            total_er_visits=("er_visit_flag", "sum"),
            total_claim_cost_usd=("total_claim_cost", lambda s: round(float(s.sum()), 2)),
        )
    )
    payer_summary = payer_pat.merge(payer_enc, on="payer_name")
    payer_summary["hba1c_distortion_pp"] = (
        payer_summary["naive_hba1c_pct"] - payer_summary["nested_hba1c_pct"]
    ).round(2)
    payer_summary["bp_distortion_pp"] = (
        payer_summary["naive_bp_pct"] - payer_summary["nested_bp_pct"]
    ).round(2)
    payer_summary = payer_summary.sort_values("nested_hba1c_pct", ascending=False).reset_index(drop=True)

    # Risk decile summary
    decile_summary = (
        patient_df.groupby("patient_risk_decile", as_index=False)
        .agg(
            patients=("patient_id", "count"),
            avg_risk_score=("patient_risk_score", lambda s: round(float(s.mean()), 2)),
            uncontrolled_hba1c_pct=("patient_uncontrolled_hba1c_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            uncontrolled_bp_pct=("patient_uncontrolled_bp_flag", lambda s: round(float(s.mean()) * 100.0, 2)),
            avg_er_visits=("er_visit_count", lambda s: round(float(s.mean()), 2)),
            total_er_visits=("er_visit_count", "sum"),
            total_er_cost_usd=("er_claim_cost_usd", lambda s: round(float(s.sum()), 2)),
        )
        .sort_values("patient_risk_decile")
        .reset_index(drop=True)
    )

    # Default Care-Coordinator Capacity Simulator scenarios
    default_sim = simulate_care_coordinator_capacity(
        patient_df, outreach_calls_per_nurse_day=18, target_min_decile=9
    )
    simulator_scenarios = []
    for decile in [10, 9, 8, 7]:
        for calls in [12, 18, 24, 30]:
            simulator_scenarios.append(
                simulate_care_coordinator_capacity(
                    patient_df, outreach_calls_per_nurse_day=calls, target_min_decile=decile
                )
            )

    top_distortion_row = lod_df.sort_values("hba1c_naive_distortion_pp", ascending=False).iloc[0]

    snapshot: Dict[str, Any] = {
        "source_mode": source_mode,
        "cohort_summary": {
            "unique_patients": int(patient_df["patient_id"].nunique()),
            "total_encounters": int(len(episodes_df)),
            "payers_count": int(episodes_df["payer_name"].nunique()),
            "conditions_count": int(episodes_df["condition_code"].nunique()),
            "total_er_visits": int(episodes_df["er_visit_flag"].sum()),
            "er_visit_rate_pct": round(float(episodes_df["er_visit_flag"].mean()) * 100.0, 2),
            "total_claim_cost_usd": round(float(episodes_df["total_claim_cost"].sum()), 2),
            "patient_nested_uncontrolled_hba1c_pct": overall_pat_hba1c,
            "naive_encounter_uncontrolled_hba1c_pct": overall_enc_hba1c,
            "overall_hba1c_naive_distortion_pp": round(overall_enc_hba1c - overall_pat_hba1c, 2),
            "patient_nested_uncontrolled_bp_pct": overall_pat_bp,
            "naive_encounter_uncontrolled_bp_pct": overall_enc_bp,
            "overall_bp_naive_distortion_pp": round(overall_enc_bp - overall_pat_bp, 2),
            "patient_med_adherence_gap_pct": overall_med_gap,
            "patient_preventive_gap_pct": overall_prev_gap,
            "avg_hba1c_pct": round(float(episodes_df["hba1c_pct"].dropna().mean()), 2),
            "avg_sbp_mmhg": round(float(episodes_df["systolic_bp_mmhg"].dropna().mean()), 1),
            "avg_dbp_mmhg": round(float(episodes_df["diastolic_bp_mmhg"].dropna().mean()), 1),
            "avg_bmi_kg_m2": round(float(episodes_df["bmi_kg_m2"].dropna().mean()), 1),
        },
        "highest_lod_distortion_slice": {
            "payer_name": str(top_distortion_row["payer_name"]),
            "condition_code": str(top_distortion_row["condition_code"]),
            "condition_name": str(top_distortion_row["condition_name"]),
            "nested_lod_hba1c_pct": float(top_distortion_row["nested_lod_hba1c_pct"]),
            "naive_encounter_hba1c_pct": float(top_distortion_row["naive_encounter_hba1c_pct"]),
            "hba1c_naive_distortion_pp": float(top_distortion_row["hba1c_naive_distortion_pp"]),
        },
        "payer_benchmarks": payer_summary.to_dict(orient="records"),
        "payer_condition_lod_benchmarks": lod_df.to_dict(orient="records"),
        "risk_decile_summary": decile_summary.to_dict(orient="records"),
        "default_capacity_simulation": default_sim,
        "capacity_simulator_scenarios": simulator_scenarios,
    }
    if contract_audit is not None:
        snapshot["data_contract_audit"] = contract_audit
    if psi_monitor is not None:
        snapshot["care_gap_psi_monitor"] = psi_monitor
    return snapshot


def save_snapshot(snapshot: Dict[str, Any], path: Path) -> None:
    """Persist ``readout_snapshot.json``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
