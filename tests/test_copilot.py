"""Tests for the Synthea Clinical SQL Copilot and RN Outreach Queue."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ehrmart.copilot import (
    build_outreach_queue,
    query_clinical_cohort,
    resolve_clinical_question,
    validate_readonly_sql,
)

ROOT = Path(__file__).resolve().parents[1]


def _sample_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    p_csv = ROOT / "data" / "export" / "patient_cohort_summary.csv"
    l_csv = ROOT / "data" / "export" / "payer_condition_lod_benchmarks.csv"
    if p_csv.exists() and l_csv.exists():
        return pd.read_csv(p_csv), pd.read_csv(l_csv)
    p = pd.DataFrame(
        [
            {
                "patient_id": "PAT-001",
                "payer_name": "Medicare",
                "condition_name": "Type 2 Diabetes Mellitus",
                "patient_risk_decile": 10,
                "er_visit_count": 4.0,
                "patient_uncontrolled_hba1c_flag": 1,
                "patient_uncontrolled_bp_flag": 1,
                "max_hba1c_pct": 10.2,
                "max_sbp_mmhg": 155.0,
                "total_claim_cost_usd": 12450.0,
            }
        ]
    )
    lod_sample = pd.DataFrame(
        [
            {
                "payer_name": "Medicare",
                "condition_name": "Type 2 Diabetes Mellitus",
                "unique_patients": 100,
                "total_encounters": 500,
                "nested_lod_hba1c_pct": 31.2,
                "naive_encounter_hba1c_pct": 49.0,
                "hba1c_naive_distortion_pp": 17.8,
                "nested_lod_bp_pct": 33.4,
                "total_er_visits": 88.0,
            }
        ]
    )
    return p, lod_sample


def test_clinical_sql_guardrail() -> None:
    ok, _ = validate_readonly_sql("DELETE FROM patient_cohort")
    assert not ok
    ok, _ = validate_readonly_sql("SELECT * FROM patient_cohort LIMIT 5")
    assert ok


def test_clinical_copilot_and_outreach_queue() -> None:
    patient_df, lod_df = _sample_frames()
    for prompt in [
        "Compare nested LOD distortion across payers",
        "Show ER burden by risk decile",
        "Uncontrolled blood pressure by payer",
        "List highest risk patients for outreach",
    ]:
        res = resolve_clinical_question(prompt)
        out_df, err = query_clinical_cohort(res["sql"], patient_df=patient_df, lod_df=lod_df)
        assert err is None, f"Unexpected clinical SQL error: {err}"
        assert len(out_df) > 0

    q = build_outreach_queue(patient_df, min_decile=9, limit=25)
    assert len(q) > 0
    assert {"Outreach_Status", "Assigned_RN", "Call_Notes"}.issubset(q.columns)
