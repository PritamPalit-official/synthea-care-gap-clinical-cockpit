"""Verification tests for the Synthea Care-Gap & Chronic Pathway Cockpit."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from ehrmart.analytics import (
    build_warehouse,
    compute_nested_lod_benchmarks,
    simulate_care_coordinator_capacity,
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def warehouse_data():
    return build_warehouse(
        raw_dir=ROOT / "data" / "raw",
        db_path=ROOT / "data" / "test_synthea_ehrmart.duckdb",
        sql_path=ROOT / "sql" / "prep_synthea_episodes.sql",
    )


def test_synthea_cohort_dimensions(warehouse_data):
    episodes_df = warehouse_data["episodes_df"]
    patient_df = warehouse_data["patient_df"]
    lod_df = warehouse_data["lod_df"]

    assert len(episodes_df) == 60000
    assert patient_df["patient_id"].nunique() == 6500
    assert episodes_df["payer_name"].nunique() == 6
    assert set(episodes_df["payer_name"].unique()) == {
        "Medicare",
        "Medicaid",
        "BlueCross",
        "UnitedHealthcare",
        "Aetna",
        "Self-Pay",
    }
    assert episodes_df["condition_code"].nunique() == 4
    assert len(lod_df) == 24  # 6 payers x 4 chronic conditions


def test_loinc_care_gap_flag_logic(warehouse_data):
    episodes_df = warehouse_data["episodes_df"]

    # HbA1c >= 9.0% (LOINC 4548-4) must match uncontrolled_hba1c_flag exactly
    has_a1c = episodes_df["hba1c_pct"].notna()
    expected_a1c_flag = (episodes_df.loc[has_a1c, "hba1c_pct"] >= 9.0).astype(int)
    assert (episodes_df.loc[has_a1c, "uncontrolled_hba1c_flag"] == expected_a1c_flag).all()
    assert (episodes_df.loc[~has_a1c, "uncontrolled_hba1c_flag"] == 0).all()

    # SBP >= 140 OR DBP >= 90 (LOINC 8480-6 / 8462-4) must match uncontrolled_bp_flag exactly
    expected_bp_flag = (
        (episodes_df["systolic_bp_mmhg"] >= 140.0) | (episodes_df["diastolic_bp_mmhg"] >= 90.0)
    ).astype(int)
    assert (episodes_df["uncontrolled_bp_flag"] == expected_bp_flag).all()


def test_nested_fixed_include_lod_vs_naive_distortion(warehouse_data):
    episodes_df = warehouse_data["episodes_df"]
    sql_lod_df = warehouse_data["lod_df"].sort_values(["payer_name", "condition_code"]).reset_index(drop=True)
    py_lod_df = compute_nested_lod_benchmarks(episodes_df)

    # DuckDB SQL nested LOD must match Pandas {FIXED Payer, Condition : AVG({INCLUDE Patient : MAX(Flag)})}
    pd.testing.assert_series_equal(
        sql_lod_df["nested_lod_hba1c_pct"],
        py_lod_df["nested_lod_hba1c_pct"],
        atol=0.02,
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sql_lod_df["naive_encounter_hba1c_pct"],
        py_lod_df["naive_encounter_hba1c_pct"],
        atol=0.02,
        check_names=False,
    )

    # Naive encounter averages systematically inflate uncontrolled rates over patient-deduplicated LOD
    assert (sql_lod_df["hba1c_naive_distortion_pp"] > 5.0).all()
    assert (sql_lod_df["bp_naive_distortion_pp"] > 3.0).all()


def test_care_coordinator_capacity_simulator_monotonicity(warehouse_data):
    patient_df = warehouse_data["patient_df"]

    # 1. Increasing outreach calls per nurse/day must monotonically increase impact
    call_grid = [8, 14, 20, 28, 36]
    results_calls = [
        simulate_care_coordinator_capacity(
            patient_df, outreach_calls_per_nurse_day=c, target_min_decile=8
        )
        for c in call_grid
    ]
    engaged = [r["patients_engaged"] for r in results_calls]
    er_avoided = [r["projected_er_visits_avoided"] for r in results_calls]
    savings = [r["projected_payer_cost_savings_usd"] for r in results_calls]

    assert all(x <= y for x, y in zip(engaged, engaged[1:]))
    assert all(x <= y for x, y in zip(er_avoided, er_avoided[1:]))
    assert all(x <= y for x, y in zip(savings, savings[1:]))
    assert er_avoided[-1] > er_avoided[0]
    assert savings[-1] > savings[0]

    # 2. Broadening target high-risk cohort (Decile 10 -> Deciles 9-10 -> Deciles 8-10)
    #    at high capacity increases total ER avoided while Decile 10 preserves highest call efficiency
    res_d10 = simulate_care_coordinator_capacity(
        patient_df, outreach_calls_per_nurse_day=24, target_min_decile=10
    )
    res_d9 = simulate_care_coordinator_capacity(
        patient_df, outreach_calls_per_nurse_day=24, target_min_decile=9
    )
    res_d8 = simulate_care_coordinator_capacity(
        patient_df, outreach_calls_per_nurse_day=24, target_min_decile=8
    )

    assert res_d10["projected_er_visits_avoided"] <= res_d9["projected_er_visits_avoided"]
    assert res_d9["projected_er_visits_avoided"] <= res_d8["projected_er_visits_avoided"]
    assert res_d10["er_visits_avoided_per_100_calls"] >= res_d9["er_visits_avoided_per_100_calls"]


def test_snapshot_and_chart_artifacts_exist():
    snapshot_path = ROOT / "assets" / "readout_snapshot.json"
    assert snapshot_path.exists()
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["cohort_summary"]["unique_patients"] == 6500
    assert snapshot["cohort_summary"]["total_encounters"] == 60000

    expected_charts = [
        "01_nested_lod_vs_naive_payer_gap.png",
        "02_condition_care_gap_heatmap.png",
        "03_risk_decile_er_burden.png",
        "04_care_coordinator_capacity_simulator.png",
    ]
    for name in expected_charts:
        assert (ROOT / "images" / name).exists()
