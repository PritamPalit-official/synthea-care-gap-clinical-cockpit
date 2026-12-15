"""Verification tests for the Synthea Care-Gap & Chronic Pathway Cockpit."""

from __future__ import annotations

import io
import json
import logging
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api import app as fastapi_app
from ehrmart.analytics import (
    build_warehouse,
    compute_nested_lod_benchmarks,
    simulate_care_coordinator_capacity,
)
from ehrmart.benchmark import run_scale_benchmark
from ehrmart.contracts import (
    EncounterRecord,
    audit_encounter_contracts,
    classify_psi_status,
    compute_care_gap_psi_monitor,
    compute_psi,
)
from ehrmart.demo_gif import build_demo_gif
from ehrmart.pipeline import run_pipeline
from ehrmart.portal import build_clinical_portal
from ehrmart.report import render_clinical_audit_html, save_clinical_audit_html
from ehrmart.synthea_loader import (
    load_synthea_bundle,
    map_loinc_observations,
    run_synthea_bundle_pipeline,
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
    assert (tmp_path / "assets" / "clinical_audit_report.html").exists()


def test_real_mitre_synthea_bundle_loader_and_quarantine(tmp_path):
    # Minimal 4-table MITRE Synthea export with standard UPPERCASE column names
    patients_csv = (
        "Id,BIRTHDATE,GENDER,RACE,ETHNICITY,CITY\n"
        "PAT-REAL-1,1965-04-12,F,white,nonhispanic,Boston\n"
        "PAT-REAL-2,1972-09-23,M,black,nonhispanic,Cambridge\n"
    )
    encounters_csv = (
        "Id,START,STOP,PATIENT,PAYER,ENCOUNTERCLASS,TOTAL_CLAIM_COST,REASONCODE,REASONDESCRIPTION\n"
        "ENC-REAL-1,2025-01-15T10:00:00Z,2025-01-15T11:00:00Z,"
        "PAT-REAL-1,PAY-MED,ambulatory,250.0,44054006,Type 2 Diabetes Mellitus\n"
        "ENC-REAL-2,2025-04-20T09:00:00Z,2025-04-20T12:00:00Z,"
        "PAT-REAL-1,PAY-MED,emergency,2400.0,44054006,Type 2 Diabetes Mellitus\n"
        "ENC-REAL-3,2025-10-10T14:00:00Z,2025-10-10T15:00:00Z,"
        "PAT-REAL-2,PAY-COM,ambulatory,190.0,59621000,Essential Hypertension\n"
        "ENC-REAL-BAD,2025-10-12T14:00:00Z,2025-10-12T15:00:00Z,"
        "PAT-REAL-2,PAY-COM,ambulatory,180.0,59621000,Essential Hypertension\n"
    )
    observations_csv = (
        "DATE,PATIENT,ENCOUNTER,CATEGORY,CODE,DESCRIPTION,VALUE,UNITS,TYPE\n"
        "2025-01-15,PAT-REAL-1,ENC-REAL-1,laboratory,4548-4,Hemoglobin A1c,9.6,%,numeric\n"
        "2025-01-15,PAT-REAL-1,ENC-REAL-1,vital-signs,8480-6,Systolic BP,148,mm[Hg],numeric\n"
        "2025-01-15,PAT-REAL-1,ENC-REAL-1,vital-signs,8462-4,Diastolic BP,92,mm[Hg],numeric\n"
        "2025-04-20,PAT-REAL-1,ENC-REAL-2,laboratory,4548-4,Hemoglobin A1c,9.9,%,numeric\n"
        "2025-04-20,PAT-REAL-1,ENC-REAL-2,vital-signs,8480-6,Systolic BP,152,mm[Hg],numeric\n"
        "2025-04-20,PAT-REAL-1,ENC-REAL-2,vital-signs,8462-4,Diastolic BP,94,mm[Hg],numeric\n"
        "2025-10-10,PAT-REAL-2,ENC-REAL-3,laboratory,4548-4,Hemoglobin A1c,6.4,%,numeric\n"
        "2025-10-10,PAT-REAL-2,ENC-REAL-3,vital-signs,8480-6,Systolic BP,122,mm[Hg],numeric\n"
        "2025-10-10,PAT-REAL-2,ENC-REAL-3,vital-signs,8462-4,Diastolic BP,78,mm[Hg],numeric\n"
        "2025-10-12,PAT-REAL-2,ENC-REAL-BAD,laboratory,4548-4,Hemoglobin A1c,48.0,%,numeric\n"
    )
    conditions_csv = (
        "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION\n"
        "2025-01-15,,PAT-REAL-1,ENC-REAL-1,44054006,Type 2 Diabetes Mellitus\n"
        "2025-10-10,,PAT-REAL-2,ENC-REAL-3,59621000,Essential Hypertension\n"
    )

    bundle = {
        "patients": io.BytesIO(patients_csv.encode("utf-8")),
        "encounters": io.BytesIO(encounters_csv.encode("utf-8")),
        "observations": io.BytesIO(observations_csv.encode("utf-8")),
        "conditions": io.BytesIO(conditions_csv.encode("utf-8")),
    }
    res = run_synthea_bundle_pipeline(bundle, sql_path=ROOT / "sql" / "prep_synthea_episodes.sql")
    assert res["loinc_summary"]["counts_by_loinc"]["4548-4"] == 4
    assert res["loinc_summary"]["counts_by_loinc"]["8480-6"] == 3
    assert res["loinc_summary"]["counts_by_loinc"]["8462-4"] == 3
    assert res["contract_audit"]["total_audited"] == 4
    assert res["contract_audit"]["valid_records"] == 3
    assert res["contract_audit"]["quarantined_records"] == 1
    assert len(res["quarantine_df"]) == 1

    # Also test directory loading & missing table error
    for name, txt in [
        ("patients.csv", patients_csv),
        ("encounters.csv", encounters_csv),
        ("observations.csv", observations_csv),
        ("conditions.csv", conditions_csv),
    ]:
        (tmp_path / name).write_text(txt, encoding="utf-8")
    loaded = load_synthea_bundle(tmp_path)
    assert len(loaded["patients"]) == 2
    loinc_map = map_loinc_observations(loaded["observations"])
    assert loinc_map["mapped_loinc_observations"] == 10

    with pytest.raises(ValueError, match="Missing required MITRE Synthea table"):
        load_synthea_bundle({"patients": io.BytesIO(patients_csv.encode("utf-8"))})


def test_clinical_audit_html_report(tmp_path):
    snapshot = json.loads((ROOT / "assets" / "readout_snapshot.json").read_text(encoding="utf-8"))
    html_str = render_clinical_audit_html(snapshot)
    assert "6,500 patients" in html_str
    assert "60,000 longitudinal encounters" in html_str
    assert "+18.56 pp" in html_str
    assert "FIXED [Payer_Name], [Condition_Code]" in html_str
    out_file = save_clinical_audit_html(snapshot, tmp_path / "audit.html")
    assert out_file.exists()


def test_tableau_xml_workbook_structure_and_lods():
    twb_path = ROOT / "tableau" / "synthea_care_gap_cockpit.twb"
    assert twb_path.exists()
    tree = ET.parse(twb_path)
    root = tree.getroot()
    assert root.tag == "workbook"

    # Verify CSV data source file reference
    textscan_conns = root.findall(".//connection[@class='textscan']")
    assert len(textscan_conns) == 1
    assert textscan_conns[0].attrib["filename"] == "synthea_clinical_episodes.csv"
    assert textscan_conns[0].attrib["directory"] == "data/export"

    # Verify nested FIXED / INCLUDE LOD formulas
    formulas = [c.attrib.get("formula", "") for c in root.findall(".//calculation")]
    expected_hba1c_lod = (
        "{ FIXED [payer_name], [condition_code] : "
        "AVG({ INCLUDE [patient_id] : MAX([uncontrolled_hba1c_flag]) }) }"
    )
    expected_bp_lod = (
        "{ FIXED [payer_name], [condition_code] : "
        "AVG({ INCLUDE [patient_id] : MAX([uncontrolled_bp_flag]) }) }"
    )
    assert any(expected_hba1c_lod in f for f in formulas)
    assert any(expected_bp_lod in f for f in formulas)

    # Verify Nurse Capacity & Target Decile parameters exist
    param_names = {c.attrib.get("name") for c in root.findall(".//datasource[@name='Parameters']/column")}
    assert {
        "[p_Outreach_Calls_Per_Nurse_Day]",
        "[p_Target_High_Risk_Decile]",
        "[p_Care_Coordinator_FTE]",
        "[p_ER_Reduction_Lift]",
    }.issubset(param_names)


def test_fastapi_microservice_endpoints_and_json_logging(caplog):
    client = TestClient(fastapi_app)
    with caplog.at_level(logging.INFO, logger="ehrmart.api"):
        r_health = client.get("/health")
        assert r_health.status_code == 200
        h_json = r_health.json()
        assert h_json["status"] == "healthy"
        assert h_json["unique_patients"] == 6500
        assert h_json["total_encounters"] == 60000
        assert "X-Request-ID" in r_health.headers

        r_cohort = client.get("/cohort/care-gap", params={"payer_name": "Medicaid"})
        assert r_cohort.status_code == 200
        c_json = r_cohort.json()
        assert c_json["matched_slices"] == 4
        assert c_json["cohort_summary"]["overall_hba1c_naive_distortion_pp"] == 18.56

        r_sim = client.post(
            "/simulate/outreach-roi",
            json={"outreach_calls_per_nurse_day": 18, "target_min_decile": 9, "nurse_fte": 4},
        )
        assert r_sim.status_code == 200
        s_json = r_sim.json()
        assert s_json["projected_er_visits_avoided"] == 1705.8
        assert s_json["projected_payer_cost_savings_usd"] == 4755659.79

        r_bad_sim = client.post("/simulate/outreach-roi", json={"target_min_decile": 15})
        assert r_bad_sim.status_code == 422

        r_mon = client.get("/monitoring/contracts")
        assert r_mon.status_code == 200
        m_json = r_mon.json()
        assert m_json["data_contract_audit"]["pass_rate_pct"] == 100.0
        assert m_json["care_gap_psi_monitor"]["max_psi"] <= 0.000649

        r_metrics = client.get("/metrics")
        assert r_metrics.status_code == 200
        met_json = r_metrics.json()
        assert met_json["requests_total"] >= 5
        assert met_json["clinical_gauges"]["hba1c_naive_distortion_pp"] == 18.56


def test_scale_benchmark_demo_gif_and_portal(tmp_path):
    bench = run_scale_benchmark(
        encounter_sizes=[2000],
        sql_path=ROOT / "sql" / "prep_synthea_episodes.sql",
        output_path=tmp_path / "bench.json",
    )
    assert len(bench["scales"]) == 1
    assert bench["scales"][0]["n_encounters"] == 2000
    assert bench["scales"][0]["contract_pass_rate_pct"] == 100.0
    assert (tmp_path / "bench.json").exists()

    gif_path = build_demo_gif(out_path=tmp_path / "demo.gif")
    assert gif_path.exists()
    assert gif_path.stat().st_size > 10000

    portal_paths = build_clinical_portal(
        snapshot_path=ROOT / "assets" / "readout_snapshot.json",
        benchmark_path=tmp_path / "bench.json",
        site_dir=tmp_path / "site",
    )
    assert portal_paths["index"].exists()
    assert portal_paths["audit_report"].exists()
    html_text = portal_paths["index"].read_text(encoding="utf-8")
    assert "Plotly.newPlot" in html_text
    assert "clinical_audit_report.html" in html_text
