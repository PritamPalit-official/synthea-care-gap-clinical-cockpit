"""Streamlit EHR Pathway & Longitudinal Care-Gap Clinical Cockpit."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from ehrmart.analytics import simulate_care_coordinator_capacity
from ehrmart.copilot import (
    PRESET_CLINICAL_QUESTIONS,
    build_outreach_queue,
    query_clinical_cohort,
    resolve_clinical_question,
    safe_read_secret,
)
from ehrmart.pipeline import run_pipeline
from ehrmart.report import render_clinical_audit_html
from ehrmart.synthea_loader import run_synthea_bundle_pipeline

ROOT = Path(__file__).resolve().parent
SNAPSHOT_PATH = ROOT / "assets" / "readout_snapshot.json"
PATIENT_CSV = ROOT / "data" / "export" / "patient_cohort_summary.csv"
LOD_CSV = ROOT / "data" / "export" / "payer_condition_lod_benchmarks.csv"

st.set_page_config(
    page_title="Synthea Care-Gap & Chronic Pathway Cockpit",
    page_icon=":hospital:",
    layout="wide",
)


@st.cache_data
def load_cockpit_assets():
    if not (SNAPSHOT_PATH.exists() and PATIENT_CSV.exists() and LOD_CSV.exists()):
        run_pipeline(ROOT)
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    if "data_contract_audit" not in snapshot or "care_gap_psi_monitor" not in snapshot:
        run_pipeline(ROOT)
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    patient_df = pd.read_csv(PATIENT_CSV)
    lod_df = pd.read_csv(LOD_CSV)
    return snapshot, patient_df, lod_df


with st.sidebar:
    st.header("Data Source & Audit Export")
    data_mode = st.radio(
        "Cohort Source",
        options=["Verified 60K Cohort (seed=42)", "Upload MITRE Synthea CSV Bundle"],
        index=0,
    )
    uploaded_tables = {}
    loinc_summary = None
    quarantine_df = pd.DataFrame()
    use_uploaded_bundle = False

    if data_mode == "Upload MITRE Synthea CSV Bundle":
        st.caption(
            "Upload the 4 core MITRE Synthea exports "
            "(plus optional payers/medications/procedures/immunizations)."
        )
        f_patients = st.file_uploader("patients.csv (required)", type=["csv"], key="up_patients")
        f_encounters = st.file_uploader("encounters.csv (required)", type=["csv"], key="up_encounters")
        f_observations = st.file_uploader("observations.csv (required)", type=["csv"], key="up_observations")
        f_conditions = st.file_uploader("conditions.csv (required)", type=["csv"], key="up_conditions")
        with st.expander("Optional Synthea CSVs"):
            f_payers = st.file_uploader("payers.csv", type=["csv"], key="up_payers")
            f_medications = st.file_uploader("medications.csv", type=["csv"], key="up_medications")
            f_procedures = st.file_uploader("procedures.csv", type=["csv"], key="up_procedures")
            f_immunizations = st.file_uploader("immunizations.csv", type=["csv"], key="up_immunizations")

        if f_patients and f_encounters and f_observations and f_conditions:
            uploaded_tables = {
                "patients": f_patients,
                "encounters": f_encounters,
                "observations": f_observations,
                "conditions": f_conditions,
                "payers": f_payers,
                "medications": f_medications,
                "procedures": f_procedures,
                "immunizations": f_immunizations,
            }
            use_uploaded_bundle = True
        else:
            st.info("Upload all 4 required CSVs to activate real-data MITRE Synthea mode.")

if use_uploaded_bundle:
    try:
        bundle_res = run_synthea_bundle_pipeline(uploaded_tables, sql_path=ROOT / "sql" / "prep_synthea_episodes.sql")
        snapshot = bundle_res["snapshot"]
        patient_df = bundle_res["patient_df"]
        lod_df = bundle_res["lod_df"]
        quarantine_df = bundle_res["quarantine_df"]
        loinc_summary = bundle_res["loinc_summary"]
        st.sidebar.success(
            f"Loaded {snapshot['cohort_summary']['total_encounters']:,} encounters "
            f"({loinc_summary['mapped_loinc_observations']:,} LOINC readings mapped)"
        )
    except Exception as exc:  # noqa: BLE001
        st.sidebar.error(f"Synthea bundle error: {exc}")
        snapshot, patient_df, lod_df = load_cockpit_assets()
else:
    snapshot, patient_df, lod_df = load_cockpit_assets()

audit_html_bytes = render_clinical_audit_html(
    snapshot=snapshot,
    quarantine_df=quarantine_df if not quarantine_df.empty else None,
    loinc_summary=loinc_summary,
).encode("utf-8")

with st.sidebar:
    st.divider()
    st.subheader("Printable Clinical Audit")
    st.download_button(
        label="Download Clinical Audit HTML Report",
        data=audit_html_bytes,
        file_name="synthea_clinical_audit_report.html",
        mime="text/html",
        use_container_width=True,
    )

cs = snapshot["cohort_summary"]

st.title("Longitudinal Patient Care-Gap & Chronic Disease Pathway Cockpit")
st.caption(
    f"Source: `{snapshot['source_mode']}` | MITRE Synthea Relational EHR Model | DuckDB Episode Mart | "
    "Nested Tableau Public LOD Benchmarks & Care-Coordinator Capacity Simulator"
)

kpi1, kpi2, kpi3, kpi4, kpi5 = st.columns(5)
kpi1.metric("Chronic Patients", f"{cs['unique_patients']:,}")
kpi2.metric("Longitudinal Encounters", f"{cs['total_encounters']:,}")
kpi3.metric(
    "Nested LOD HbA1c >=9%",
    f"{cs['patient_nested_uncontrolled_hba1c_pct']:.2f}%",
    delta=(
        f"Naive: {cs['naive_encounter_uncontrolled_hba1c_pct']:.2f}% "
        f"(+{cs['overall_hba1c_naive_distortion_pp']:.2f} pp)"
    ),
    delta_color="inverse",
)
kpi4.metric(
    "Nested LOD BP >=140/90",
    f"{cs['patient_nested_uncontrolled_bp_pct']:.2f}%",
    delta=f"Naive: {cs['naive_encounter_uncontrolled_bp_pct']:.2f}% (+{cs['overall_bp_naive_distortion_pp']:.2f} pp)",
    delta_color="inverse",
)
kpi5.metric(
    "ER Visit Rate",
    f"{cs['er_visit_rate_pct']:.2f}%",
    delta=f"{cs['total_er_visits']:,} total ER visits",
    delta_color="off",
)

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(
    [
        "Nested LOD Benchmarks",
        "Care-Coordinator Simulator",
        "Pathway & Risk Deciles",
        "Tableau LOD Spec & Charts",
        "Data Contracts & PSI Drift",
        "Clinical Copilot & Outreach",
    ]
)

with tab1:
    st.subheader("Patient-Deduplicated Nested LOD vs. Naive Encounter Average")
    st.code(
        "{FIXED [Payer_Name], [Condition_Code] : AVG({INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag])})}",
        language="sql",
    )
    payers = ["All Payers"] + sorted(lod_df["payer_name"].unique().tolist())
    selected_payer = st.selectbox("Filter by Payer", payers)
    filtered_lod = lod_df if selected_payer == "All Payers" else lod_df[lod_df["payer_name"] == selected_payer]
    st.dataframe(
        filtered_lod[
            [
                "payer_name",
                "condition_name",
                "unique_patients",
                "total_encounters",
                "avg_visits_per_patient",
                "nested_lod_hba1c_pct",
                "naive_encounter_hba1c_pct",
                "hba1c_naive_distortion_pp",
                "nested_lod_bp_pct",
                "naive_encounter_bp_pct",
                "er_visit_rate_pct",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

with tab2:
    st.subheader("Care-Coordinator Capacity Parameter Simulator")
    c1, c2, c3, c4 = st.columns(4)
    calls_per_day = c1.slider("Outreach Calls / Nurse / Day", min_value=8, max_value=36, value=18, step=2)
    target_decile = c2.selectbox(
        "Target High-Risk Decile Cutoff",
        options=[10, 9, 8, 7, 6],
        index=1,
        format_func=lambda d: f"Deciles {d}-10 (Top {(11 - d) * 10}%)",
    )
    nurse_fte = c3.slider("Care Coordinator FTE", min_value=2, max_value=12, value=4, step=1)
    er_lift = c4.slider("ER Reduction Effectiveness (%)", min_value=15, max_value=40, value=28, step=1)

    sim = simulate_care_coordinator_capacity(
        patient_df=patient_df,
        outreach_calls_per_nurse_day=calls_per_day,
        target_min_decile=target_decile,
        nurse_fte=nurse_fte,
        er_reduction_effectiveness=er_lift / 100.0,
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Annual Call Capacity", f"{sim['annual_outreach_call_capacity']:,}")
    m2.metric("High-Risk Patients Engaged", f"{sim['patients_engaged']:,} / {sim['eligible_high_risk_patients']:,}")
    m3.metric("Preventable ER Visits Avoided", f"{sim['projected_er_visits_avoided']:,.1f}")
    m4.metric("Projected Payer Savings", f"${sim['projected_payer_cost_savings_usd']:,.0f}")

    st.info(
        f"Targeting **{sim['target_cohort_label']}** with **{nurse_fte} RN FTE** at "
        f"**{calls_per_day} calls/day** achieves **{sim['capacity_utilization_pct']}%** capacity utilization "
        f"and **{sim['er_visits_avoided_per_100_calls']} ER visits avoided per 100 outreach calls**."
    )

with tab3:
    st.subheader("Patient Risk Decile Stratification & LOINC Clinical Pathways")
    dec_df = pd.DataFrame(snapshot["risk_decile_summary"])
    st.dataframe(dec_df, use_container_width=True, hide_index=True)

with tab4:
    st.subheader("Generated Cockpit Visualizations")
    img_col1, img_col2 = st.columns(2)
    img_col1.image(str(ROOT / "images" / "01_nested_lod_vs_naive_payer_gap.png"), use_container_width=True)
    img_col2.image(str(ROOT / "images" / "02_condition_care_gap_heatmap.png"), use_container_width=True)
    img_col3, img_col4 = st.columns(2)
    img_col3.image(str(ROOT / "images" / "03_risk_decile_er_burden.png"), use_container_width=True)
    img_col4.image(str(ROOT / "images" / "04_care_coordinator_capacity_simulator.png"), use_container_width=True)

with tab5:
    st.subheader("Pydantic v2 LOINC Data Contracts & Care-Gap PSI Drift Monitor")
    audit = snapshot["data_contract_audit"]
    psi_mon = snapshot["care_gap_psi_monitor"]
    dims = psi_mon["dimensions"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Encounters Audited", f"{audit['total_audited']:,}")
    c2.metric("Contract Pass Rate", f"{audit['pass_rate_pct']:.2f}%")
    c3.metric("Quarantined Errors", f"{audit['quarantined_records']:,}")
    c4.metric(
        f"Max PSI ({psi_mon['recent_quarter']} vs Q1-Q3)",
        f"{psi_mon['max_psi']:.6f}",
        delta=psi_mon["overall_status"],
        delta_color="normal" if psi_mon["overall_status"] == "Stable" else "inverse",
    )

    p1, p2, p3 = st.columns(3)
    p1.metric(
        "Uncontrolled HbA1c PSI",
        f"{dims['uncontrolled_hba1c']['psi']:.6f}",
        delta=f"{dims['uncontrolled_hba1c']['delta_pp']:+.2f} pp ({dims['uncontrolled_hba1c']['status']})",
    )
    p2.metric(
        "Uncontrolled BP PSI",
        f"{dims['uncontrolled_bp']['psi']:.6f}",
        delta=f"{dims['uncontrolled_bp']['delta_pp']:+.2f} pp ({dims['uncontrolled_bp']['status']})",
    )
    p3.metric(
        "Payer Mix PSI",
        f"{dims['payer_mix']['psi']:.6f}",
        delta=f"{dims['payer_mix']['categories_count']} payers ({dims['payer_mix']['status']})",
    )

    if not quarantine_df.empty:
        st.warning(f"{len(quarantine_df)} records quarantined by `EncounterRecord` Pydantic contract.")
        st.dataframe(quarantine_df, use_container_width=True, hide_index=True)

    chart_05 = ROOT / "images" / "05_loinc_contract_and_psi_drift.png"
    if chart_05.exists() and not use_uploaded_bundle:
        st.image(str(chart_05), use_container_width=True)

    col_bounds, col_traj = st.columns(2)
    with col_bounds:
        st.markdown("**Enforced `EncounterRecord` LOINC & Encounter Bounds**")
        bounds_rows = [
            {
                "Field": field,
                "LOINC": spec["loinc_code"],
                "Label": spec["label"],
                "Min": spec["min"],
                "Max": spec["max"] if spec["max"] is not None else "Unbounded",
                "Units": spec["units"],
            }
            for field, spec in audit["contract_bounds"].items()
        ]
        st.dataframe(pd.DataFrame(bounds_rows), use_container_width=True, hide_index=True)

    with col_traj:
        st.markdown("**Quarter-over-Quarter PSI Drift Trajectory**")
        st.dataframe(pd.DataFrame(psi_mon["quarterly_trajectory"]), use_container_width=True, hide_index=True)

with tab6:
    st.subheader("Clinical SQL Copilot & Care-Coordinator Outreach Queue")
    cl1, cl2 = st.columns([1.2, 1.8])
    preset_c = cl1.selectbox("Clinical Question Preset", options=list(PRESET_CLINICAL_QUESTIONS.keys()), index=0)
    custom_c = cl2.text_input(
        "Or ask a cohort question",
        placeholder="e.g., Show ER burden by risk decile or uncontrolled BP by payer",
    )
    clinical_prompt = custom_c.strip() or preset_c
    gemini_c_key = safe_read_secret("GEMINI_API_KEY")
    c_resolved = resolve_clinical_question(clinical_prompt, api_key=str(gemini_c_key) if gemini_c_key else None)

    st.caption(f"Routing Mode: **{c_resolved['mode']}** — {c_resolved['explanation']}")
    c_sql = st.text_area(
        "Read-Only DuckDB Clinical SQL (`patient_cohort`, `payer_lod_benchmarks`)",
        value=c_resolved["sql"],
        height=160,
        key="clinical_copilot_sql",
    )
    c_df, c_err = query_clinical_cohort(c_sql, patient_df=patient_df, lod_df=lod_df, max_rows=500)
    if c_err:
        st.error(c_err)
    else:
        st.dataframe(c_df, use_container_width=True, hide_index=True)
        st.download_button(
            "Download Clinical Query CSV",
            data=c_df.to_csv(index=False).encode("utf-8"),
            file_name="synthea_clinical_query.csv",
            mime="text/csv",
        )

    st.divider()
    st.markdown("#### Interactive RN Care-Coordinator Outreach Queue (`st.data_editor`)")
    min_q_decile = st.slider("Minimum Patient Risk Decile for Outreach", min_value=7, max_value=10, value=9)
    outreach_base = build_outreach_queue(patient_df, min_decile=min_q_decile, limit=50)
    edited_outreach = st.data_editor(
        outreach_base,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Outreach_Status": st.column_config.SelectboxColumn(
                "Outreach Status",
                options=["Pending", "Scheduled", "Completed", "Declined"],
                required=True,
            ),
            "Assigned_RN": st.column_config.SelectboxColumn(
                "Assigned RN",
                options=["Care_Team_A", "Care_Team_B", "Telehealth_RN", "CHW_Home_Visit"],
                required=True,
            ),
        },
        key="rn_outreach_editor",
    )
    st.download_button(
        "Export Assigned RN Outreach Roster (CSV)",
        data=edited_outreach.to_csv(index=False).encode("utf-8"),
        file_name="rn_care_coordinator_outreach_roster.csv",
        mime="text/csv",
    )
