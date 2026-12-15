"""Verification tests for the Synthea Care-Gap & Chronic Pathway Cockpit."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

from ehrmart.analytics import (
    build_warehouse,
    compute_nested_lod_benchmarks,
    simulate_care_coordinator_capacity,
)
from ehrmart.contracts import (
    EncounterRecord,
    audit_encounter_contracts,
    classify_psi_status,
    compute_care_gap_psi_monitor,
    compute_psi,
)
from ehrmart.pipeline import run_pipeline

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


def test_pydantic_encounter_contract_validation_and_quarantine(warehouse_data):
    # Valid physiological encounter passes strict Pydantic v2 contract
    valid_rec = EncounterRecord(
        encounter_id="ENC-TEST-01",
        patient_id="PAT-TEST-01",
        payer_name="Medicare",
        HbA1c=7.4,
        SBP=128.0,
        DBP=82.0,
        time_in_hospital=2,
        total_claim_cost=350.0,
    )
    assert valid_rec.hba1c_pct == 7.4
    assert valid_rec.time_in_hospital == 2

    # Impossible HbA1c (45.0%) must raise ValidationError
    with pytest.raises(ValidationError):
        EncounterRecord(
            encounter_id="ENC-BAD-A1C",
            patient_id="PAT-01",
            HbA1c=45.0,
            SBP=120.0,
            DBP=80.0,
            time_in_hospital=1,
            total_claim_cost=100.0,
        )

    # Negative claim cost must raise ValidationError
    with pytest.raises(ValidationError):
        EncounterRecord(
            encounter_id="ENC-BAD-COST",
            patient_id="PAT-01",
            HbA1c=6.8,
            SBP=120.0,
            DBP=80.0,
            time_in_hospital=1,
            total_claim_cost=-125.0,
        )

    # Out-of-bounds BP, SBP <= DBP, and zero hospital days must raise ValidationError
    with pytest.raises(ValidationError):
        EncounterRecord(encounter_id="ENC-BAD-SBP", patient_id="PAT-01", SBP=310.0, DBP=80.0)
    with pytest.raises(ValidationError):
        EncounterRecord(encounter_id="ENC-BAD-DBP", patient_id="PAT-01", SBP=120.0, DBP=20.0)
    with pytest.raises(ValidationError):
        EncounterRecord(encounter_id="ENC-BAD-ORDER", patient_id="PAT-01", SBP=105.0, DBP=115.0)
    with pytest.raises(ValidationError):
        EncounterRecord(encounter_id="ENC-BAD-LOS", patient_id="PAT-01", time_in_hospital=0)

    # Audit a mixed mini-batch and confirm corrupted records are quarantined
    sample = warehouse_data["episodes_df"].head(5).copy()
    sample.loc[sample.index[1], "hba1c_pct"] = 45.0
    sample.loc[sample.index[3], "total_claim_cost"] = -50.0
    valid_df, quarantine_df, summary = audit_encounter_contracts(sample)
    assert len(valid_df) == 3
    assert len(quarantine_df) == 2
    assert summary["quarantined_records"] == 2
    assert "quarantine_reason" in quarantine_df.columns

    # Full 60,000-encounter synthetic cohort passes 100% of LOINC contracts
    full_valid, full_quarantine, full_summary = audit_encounter_contracts(warehouse_data["episodes_df"])
    assert len(full_valid) == 60000
    assert len(full_quarantine) == 0
    assert full_summary["pass_rate_pct"] == 100.0


def test_care_gap_psi_monotonicity_and_monitor(warehouse_data):
    # Identical distributions yield exact 0.0 PSI
    psi_identical = compute_psi([700, 300], [700, 300])
    assert psi_identical == 0.0
    assert classify_psi_status(psi_identical) == "Stable"

    # Moderate shift vs severe distribution shift obeys strict monotonicity and > 0.25 trigger
    psi_mild = compute_psi([700, 300], [620, 380])
    psi_heavy = compute_psi([700, 300], [200, 800])
    assert 0.0 < psi_mild < psi_heavy
    assert psi_heavy > 0.25
    assert classify_psi_status(psi_heavy) == "Significant Drift"

    # Cohort quarter-over-quarter PSI monitor (Recent Q4 vs Baseline Q1-Q3)
    psi_mon = compute_care_gap_psi_monitor(warehouse_data["episodes_df"])
    assert psi_mon["recent_quarter"] == "2025Q4"
    assert psi_mon["baseline_quarters"] == ["2025Q1", "2025Q2", "2025Q3"]
    assert psi_mon["max_psi"] < 0.10
    assert psi_mon["overall_status"] == "Stable"
    assert set(psi_mon["dimensions"].keys()) == {"uncontrolled_hba1c", "uncontrolled_bp", "payer_mix"}
    assert len(psi_mon["quarterly_trajectory"]) == 8


def test_snapshot_and_chart_artifacts_exist():
    snapshot_path = ROOT / "assets" / "readout_snapshot.json"
    assert snapshot_path.exists()
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["cohort_summary"]["unique_patients"] == 6500
    assert snapshot["cohort_summary"]["total_encounters"] == 60000
    assert snapshot["data_contract_audit"]["pass_rate_pct"] == 100.0
    assert snapshot["care_gap_psi_monitor"]["overall_status"] == "Stable"

    expected_charts = [
        "01_nested_lod_vs_naive_payer_gap.png",
        "02_condition_care_gap_heatmap.png",
        "03_risk_decile_er_burden.png",
        "04_care_coordinator_capacity_simulator.png",
        "05_loinc_contract_and_psi_drift.png",
    ]
    for name in expected_charts:
        assert (ROOT / "images" / name).exists()


def test_end_to_end_pipeline_and_chart_generation(tmp_path, monkeypatch):
    def _fast_build_warehouse(raw_dir, db_path, sql_path):
        return build_warehouse(
            raw_dir=raw_dir,
            db_path=db_path,
            sql_path=ROOT / "sql" / "prep_synthea_episodes.sql",
            n_patients=160,
            n_encounters=800,
            seed=42,
        )

    monkeypatch.setattr("ehrmart.pipeline.build_warehouse", _fast_build_warehouse)
    result = run_pipeline(base_dir=tmp_path)

    assert result["source_mode"] == "synthetic_synthea_seed42"
    assert result["contract_audit"]["total_audited"] == 800
    assert result["contract_audit"]["pass_rate_pct"] == 100.0
    assert len(result["chart_paths"]) == 5
    for chart_path in result["chart_paths"]:
        assert Path(chart_path).exists()
    for export_path in result["exports"]:
        assert Path(export_path).exists()
    assert (tmp_path / "assets" / "readout_snapshot.json").exists()
