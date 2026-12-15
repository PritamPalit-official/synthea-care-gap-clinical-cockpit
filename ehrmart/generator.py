"""MITRE Synthea EHR loader and deterministic synthetic longitudinal generator (seed=42).

Auto-loads MITRE Synthea CSV exports from ``data/raw/`` when all 8 core tables
are present; otherwise generates a deterministic 6,500-patient, 60,000-encounter
longitudinal chronic-care cohort matching the exact MITRE Synthea relational schema.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Mapping

import numpy as np
import pandas as pd

SYNTHEA_TABLES = (
    "patients",
    "payers",
    "encounters",
    "conditions",
    "observations",
    "medications",
    "procedures",
    "immunizations",
)

RAW_TABLE_DDL: Dict[str, tuple[str, str]] = {
    "patients": ("df_patients", "CREATE OR REPLACE TABLE raw_patients AS SELECT * FROM df_patients"),
    "payers": ("df_payers", "CREATE OR REPLACE TABLE raw_payers AS SELECT * FROM df_payers"),
    "encounters": ("df_encounters", "CREATE OR REPLACE TABLE raw_encounters AS SELECT * FROM df_encounters"),
    "conditions": ("df_conditions", "CREATE OR REPLACE TABLE raw_conditions AS SELECT * FROM df_conditions"),
    "observations": ("df_observations", "CREATE OR REPLACE TABLE raw_observations AS SELECT * FROM df_observations"),
    "medications": ("df_medications", "CREATE OR REPLACE TABLE raw_medications AS SELECT * FROM df_medications"),
    "procedures": ("df_procedures", "CREATE OR REPLACE TABLE raw_procedures AS SELECT * FROM df_procedures"),
    "immunizations": (
        "df_immunizations",
        "CREATE OR REPLACE TABLE raw_immunizations AS SELECT * FROM df_immunizations",
    ),
}


def register_synthea_tables(con: Any, tables: Mapping[str, pd.DataFrame]) -> None:
    """Register and materialize the 8 normalized Synthea tables into DuckDB safely."""
    for name, df in tables.items():
        if name not in RAW_TABLE_DDL:
            raise ValueError(f"Unsupported Synthea table name: {name}")
        view_name, ddl = RAW_TABLE_DDL[name]
        con.register(view_name, df)
        con.execute(ddl)

PAYER_CONFIG = [
    ("PAY-01", "Medicare", 0.28, 0.27, 0.34, 2.7),
    ("PAY-02", "Medicaid", 0.20, 0.38, 0.41, 3.6),
    ("PAY-03", "BlueCross", 0.18, 0.18, 0.24, 2.3),
    ("PAY-04", "UnitedHealthcare", 0.14, 0.20, 0.26, 2.4),
    ("PAY-05", "Aetna", 0.11, 0.21, 0.27, 2.4),
    ("PAY-06", "Self-Pay", 0.09, 0.44, 0.47, 4.1),
]

CHRONIC_CONDITIONS = [
    ("44054006", "Type 2 Diabetes Mellitus", 0.34, 1.35, 0.95),
    ("59621000", "Essential Hypertension", 0.31, 0.72, 1.35),
    ("709044004", "Chronic Kidney Disease", 0.18, 1.25, 1.25),
    ("13645005", "Chronic Obstructive Pulmonary Disease", 0.17, 0.80, 1.10),
]

LOINC_CODES = {
    "hba1c": ("4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood", "%"),
    "sbp": ("8480-6", "Systolic blood pressure", "mm[Hg]"),
    "dbp": ("8462-4", "Diastolic blood pressure", "mm[Hg]"),
    "bmi": ("39156-5", "Body mass index (BMI) [Ratio]", "kg/m2"),
}

CONDITION_MEDS = {
    "44054006": ("860975", "Metformin hydrochloride 500 MG Oral Tablet", 18.5),
    "59621000": ("314076", "Lisinopril 10 MG Oral Tablet", 14.0),
    "709044004": ("1545653", "Empagliflozin 10 MG Oral Tablet", 165.0),
    "13645005": ("896188", "Tiotropium 0.018 MG Inhalation Capsule", 142.0),
}

CONDITION_PROCS = {
    "44054006": ("4548-4-PROC", "HbA1c point-of-care & retinal nephropathy check", 95.0),
    "59621000": ("430193006", "Home blood pressure telemonitoring review", 65.0),
    "709044004": ("71651007", "Urine albumin-to-creatinine eGFR nephrology panel", 120.0),
    "13645005": ("127783003", "Spirometry pulmonary function assessment", 110.0),
}

IMMUNIZATION_TYPES = [
    ("140", "Influenza seasonal injectable preservative free", 38.0),
    ("215", "Pneumococcal conjugate PCV 20-valent", 215.0),
    ("208", "COVID-19 mRNA LNP-S vaccine", 115.0),
]


def has_raw_synthea_csvs(raw_dir: Path) -> bool:
    """Return True if all 8 MITRE Synthea CSV files exist in ``raw_dir``."""
    return all((raw_dir / f"{name}.csv").exists() for name in SYNTHEA_TABLES)


def load_raw_synthea_csvs(raw_dir: Path) -> Dict[str, pd.DataFrame]:
    """Load the 8 MITRE Synthea CSV tables from ``raw_dir`` with normalized column names."""
    tables: Dict[str, pd.DataFrame] = {}
    for name in SYNTHEA_TABLES:
        df = pd.read_csv(raw_dir / f"{name}.csv", low_memory=False)
        df.columns = [c.strip().lower() for c in df.columns]
        tables[name] = df
    return tables


def generate_synthea_tables(
    n_patients: int = 6500,
    n_encounters: int = 60000,
    seed: int = 42,
) -> Dict[str, pd.DataFrame]:
    """Deterministically generate MITRE Synthea-schema tables.

    Models repeat-visit utilization skew where poorly controlled chronic-care
    patients generate substantially more repeat visits than controlled peers,
    creating measurable distortion between naive encounter averages and
    patient-deduplicated nested LOD benchmarks.
    """
    rng = np.random.default_rng(seed)

    # 1. Payers table
    payers_rows = []
    for pid, pname, _, _, _, _ in PAYER_CONFIG:
        payers_rows.append(
            {
                "id": pid,
                "name": pname,
                "address": f"{100 + int(pid[-2:])} Health Plaza",
                "city": "Boston",
                "state_headquartered": "MA",
                "zip": "02115",
                "phone": f"617-555-01{pid[-2:]}",
                "amount_covered": 0.0,
                "amount_uncovered": 0.0,
                "revenue": 0.0,
                "covered_encounters": 0,
                "uncovered_encounters": 0,
                "covered_medications": 0,
                "uncovered_medications": 0,
                "covered_procedures": 0,
                "uncovered_procedures": 0,
                "covered_immunizations": 0,
                "uncovered_immunizations": 0,
                "unique_customers": 0,
                "qols_avg": 0.78,
                "member_months": 0,
            }
        )
    payers_df = pd.DataFrame(payers_rows)

    # 2. Patients table (6,500 chronic-care patients)
    patient_ids = np.array([f"PAT-{i:05d}" for i in range(1, n_patients + 1)])
    payer_probs = np.array([p[2] for p in PAYER_CONFIG])
    payer_idx = rng.choice(len(PAYER_CONFIG), size=n_patients, p=payer_probs)
    patient_payer_id = np.array([PAYER_CONFIG[i][0] for i in payer_idx])
    patient_payer_hba1c_base = np.array([PAYER_CONFIG[i][3] for i in payer_idx])
    patient_payer_bp_base = np.array([PAYER_CONFIG[i][4] for i in payer_idx])
    patient_payer_visit_mult = np.array([PAYER_CONFIG[i][5] for i in payer_idx])

    cond_probs = np.array([c[2] for c in CHRONIC_CONDITIONS])
    cond_idx = rng.choice(len(CHRONIC_CONDITIONS), size=n_patients, p=cond_probs)
    primary_cond_code = np.array([CHRONIC_CONDITIONS[i][0] for i in cond_idx])
    primary_cond_desc = np.array([CHRONIC_CONDITIONS[i][1] for i in cond_idx])
    cond_hba1c_mult = np.array([CHRONIC_CONDITIONS[i][3] for i in cond_idx])
    cond_bp_mult = np.array([CHRONIC_CONDITIONS[i][4] for i in cond_idx])

    ages = rng.integers(34, 85, size=n_patients)
    birth_years = 2025 - ages
    birth_months = rng.integers(1, 13, size=n_patients)
    birth_days = rng.integers(1, 29, size=n_patients)
    birthdates = [
        f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in zip(birth_years, birth_months, birth_days)
    ]
    genders = rng.choice(["F", "M"], size=n_patients, p=[0.52, 0.48])
    races = rng.choice(
        ["white", "black", "asian", "native", "other"],
        size=n_patients,
        p=[0.58, 0.19, 0.10, 0.02, 0.11],
    )
    ethnicities = rng.choice(["nonhispanic", "hispanic"], size=n_patients, p=[0.81, 0.19])
    cities = rng.choice(
        ["Boston", "Worcester", "Springfield", "Cambridge", "Lowell", "Quincy"],
        size=n_patients,
        p=[0.32, 0.18, 0.16, 0.14, 0.10, 0.10],
    )

    # Latent glycemic & blood pressure risk phenotypes
    p_uncontrolled_hba1c = np.clip(patient_payer_hba1c_base * cond_hba1c_mult, 0.08, 0.68)
    p_uncontrolled_bp = np.clip(patient_payer_bp_base * cond_bp_mult, 0.10, 0.70)
    is_glycemic_uncontrolled = rng.random(n_patients) < p_uncontrolled_hba1c
    is_bp_uncontrolled = rng.random(n_patients) < p_uncontrolled_bp
    has_med_adherence_issue = rng.random(n_patients) < np.where(
        is_glycemic_uncontrolled | is_bp_uncontrolled, 0.56, 0.14
    )
    has_preventive_gap = rng.random(n_patients) < np.where(
        (patient_payer_id == "PAY-06") | (patient_payer_id == "PAY-02"), 0.48, 0.24
    )

    # Patient-level baseline clinical parameters
    patient_base_hba1c = np.where(
        is_glycemic_uncontrolled,
        rng.normal(10.15, 0.72, size=n_patients),
        rng.normal(6.65, 0.45, size=n_patients),
    )
    patient_base_hba1c = np.clip(patient_base_hba1c, 5.2, 13.8)

    patient_base_sbp = np.where(
        is_bp_uncontrolled,
        rng.normal(154.0, 8.0, size=n_patients),
        rng.normal(118.5, 6.0, size=n_patients),
    )
    patient_base_sbp = np.clip(patient_base_sbp, 98.0, 202.0)

    patient_base_dbp = np.where(
        is_bp_uncontrolled,
        rng.normal(95.5, 5.2, size=n_patients),
        rng.normal(73.5, 4.5, size=n_patients),
    )
    patient_base_dbp = np.clip(patient_base_dbp, 58.0, 122.0)

    patient_base_bmi = np.clip(
        rng.normal(30.8, 5.4, size=n_patients) + np.where(is_glycemic_uncontrolled, 2.2, 0.0),
        18.5,
        52.0,
    )

    # Utilization weights: uncontrolled patients generate ~2.9x-4.1x repeat visits!
    visit_weight = np.ones(n_patients, dtype=float)
    visit_weight *= np.where(is_glycemic_uncontrolled, patient_payer_visit_mult, 1.0)
    visit_weight *= np.where(is_bp_uncontrolled, 2.30, 1.0)
    visit_weight *= np.where(has_med_adherence_issue, 1.25, 1.0)
    visit_weight *= rng.uniform(0.85, 1.20, size=n_patients)

    # Guarantee minimum 2 encounters per patient and allocate remaining to reach 60,000 exact
    base_visits = np.full(n_patients, 2, dtype=int)
    remaining_enc = n_encounters - base_visits.sum()
    probs = visit_weight / visit_weight.sum()
    extra_visits = rng.multinomial(remaining_enc, probs)
    enc_counts = base_visits + extra_visits
    assert int(enc_counts.sum()) == n_encounters

    patients_df = pd.DataFrame(
        {
            "id": patient_ids,
            "birthdate": birthdates,
            "deathdate": None,
            "ssn": [f"999-{i // 100:02d}-{i % 10000:04d}" for i in range(1, n_patients + 1)],
            "drivers": [f"S{i:08d}" for i in range(1, n_patients + 1)],
            "passport": None,
            "prefix": np.where(genders == "F", "Ms.", "Mr."),
            "first": [f"Patient{i:05d}" for i in range(1, n_patients + 1)],
            "last": [f"Cohort{i % 97:02d}" for i in range(1, n_patients + 1)],
            "suffix": None,
            "maiden": None,
            "marital": rng.choice(["M", "S", "D", "W"], size=n_patients, p=[0.52, 0.28, 0.12, 0.08]),
            "race": races,
            "ethnicity": ethnicities,
            "gender": genders,
            "birthplace": "Boston  Massachusetts  US",
            "address": [f"{10 + (i % 890)} Commonwealth Ave" for i in range(1, n_patients + 1)],
            "city": cities,
            "state": "Massachusetts",
            "county": "Suffolk County",
            "zip": "02115",
            "lat": np.round(rng.uniform(42.20, 42.45, size=n_patients), 6),
            "lon": np.round(rng.uniform(-71.20, -70.98, size=n_patients), 6),
            "healthcare_expenses": np.round(enc_counts * rng.uniform(420, 980, size=n_patients), 2),
            "healthcare_coverage": np.round(enc_counts * rng.uniform(280, 760, size=n_patients), 2),
        }
    )

    # 3. Encounters table (60,000 rows)
    pat_rep_idx = np.repeat(np.arange(n_patients), enc_counts)
    enc_ids = np.array([f"ENC-{i:06d}" for i in range(1, n_encounters + 1)])

    # Longitudinal timestamps over 2024-01-01 .. 2025-12-31 (730 days)
    day_offsets = rng.integers(0, 730, size=n_encounters)
    hour_offsets = rng.integers(7, 20, size=n_encounters)
    start_ts = (
        pd.Timestamp("2024-01-01")
        + pd.to_timedelta(day_offsets, unit="D")
        + pd.to_timedelta(hour_offsets, unit="h")
    )
    duration_mins = rng.integers(25, 180, size=n_encounters)
    stop_ts = start_ts + pd.to_timedelta(duration_mins, unit="m")

    enc_pat_glyc_unc = is_glycemic_uncontrolled[pat_rep_idx]
    enc_pat_bp_unc = is_bp_uncontrolled[pat_rep_idx]
    enc_pat_med_gap = has_med_adherence_issue[pat_rep_idx]

    # Encounter class probabilities conditioned on clinical risk
    er_prob = (
        0.045
        + 0.085 * enc_pat_glyc_unc.astype(float)
        + 0.065 * enc_pat_bp_unc.astype(float)
        + 0.055 * enc_pat_med_gap.astype(float)
    )
    urgent_prob = 0.08 + 0.04 * (enc_pat_glyc_unc | enc_pat_bp_unc).astype(float)
    inpatient_prob = 0.03 + 0.04 * (enc_pat_glyc_unc & enc_pat_bp_unc).astype(float)
    u = rng.random(n_encounters)
    enc_class = np.where(
        u < er_prob,
        "emergency",
        np.where(
            u < er_prob + urgent_prob,
            "urgentcare",
            np.where(
                u < er_prob + urgent_prob + inpatient_prob,
                "inpatient",
                np.where(u < 0.72, "ambulatory", "wellness"),
            ),
        ),
    )

    base_cost = np.where(
        enc_class == "emergency",
        rng.uniform(1450, 3200, size=n_encounters),
        np.where(
            enc_class == "inpatient",
            rng.uniform(4200, 9800, size=n_encounters),
            np.where(
                enc_class == "urgentcare",
                rng.uniform(280, 560, size=n_encounters),
                rng.uniform(125, 290, size=n_encounters),
            ),
        ),
    )
    total_claim_cost = np.round(base_cost * rng.uniform(1.05, 1.35, size=n_encounters), 2)
    enc_payer_id = patient_payer_id[pat_rep_idx]
    coverage_ratio = np.where(
        enc_payer_id == "PAY-06",
        0.05,
        np.where(enc_payer_id == "PAY-02", 0.86, 0.82),
    )
    payer_coverage = np.round(total_claim_cost * coverage_ratio, 2)

    enc_cond_code = primary_cond_code[pat_rep_idx]
    enc_cond_desc = primary_cond_desc[pat_rep_idx]

    enc_class_code_map = {
        "ambulatory": ("185349003", "Encounter for check up (procedure)"),
        "wellness": ("410620009", "Well adult encounter (procedure)"),
        "urgentcare": ("702927004", "Urgent care clinic (environment)"),
        "emergency": ("50849002", "Emergency room admission (procedure)"),
        "inpatient": ("32485007", "Hospital admission (procedure)"),
    }
    enc_proc_codes = np.array([enc_class_code_map[c][0] for c in enc_class])
    enc_proc_descs = np.array([enc_class_code_map[c][1] for c in enc_class])

    encounters_df = pd.DataFrame(
        {
            "id": enc_ids,
            "start": start_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "stop": stop_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "patient": patient_ids[pat_rep_idx],
            "organization": "ORG-SYNTHEA-01",
            "provider": [f"PRV-{1 + (i % 45):03d}" for i in range(n_encounters)],
            "payer": enc_payer_id,
            "encounterclass": enc_class,
            "code": enc_proc_codes,
            "description": enc_proc_descs,
            "base_encounter_cost": np.round(base_cost, 2),
            "total_claim_cost": total_claim_cost,
            "payer_coverage": payer_coverage,
            "reasoncode": enc_cond_code,
            "reasondescription": enc_cond_desc,
        }
    )

    # 4. Conditions table (active chronic diagnoses linked to patient & index encounter)
    first_enc_pos = np.concatenate(([0], np.cumsum(enc_counts[:-1])))
    first_enc_ids = enc_ids[first_enc_pos]
    first_enc_dates = start_ts.strftime("%Y-%m-%d").to_numpy()[first_enc_pos]

    cond_rows = pd.DataFrame(
        {
            "start": first_enc_dates,
            "stop": None,
            "patient": patient_ids,
            "encounter": first_enc_ids,
            "code": primary_cond_code,
            "description": primary_cond_desc,
        }
    )
    # Add secondary hypertension comorbidity for 38% of Type 2 Diabetes & CKD patients
    comorbid_mask = ((primary_cond_code == "44054006") | (primary_cond_code == "709044004")) & (
        rng.random(n_patients) < 0.38
    )
    comorbid_df = pd.DataFrame(
        {
            "start": first_enc_dates[comorbid_mask],
            "stop": None,
            "patient": patient_ids[comorbid_mask],
            "encounter": first_enc_ids[comorbid_mask],
            "code": "59621000",
            "description": "Essential Hypertension",
        }
    )
    conditions_df = pd.concat([cond_rows, comorbid_df], ignore_index=True)

    # 5. Observations table (LOINC 4548-4 HbA1c, 8480-6 SBP, 8462-4 DBP, 39156-5 BMI)
    # Introduce small visit-level jitter around patient baseline; uncontrolled patients
    # consistently breach clinical thresholds (>= 9.0% HbA1c or >= 140/90 BP) on most visits
    hba1c_vals = np.round(
        np.clip(
            patient_base_hba1c[pat_rep_idx] + rng.normal(0.0, 0.35, size=n_encounters),
            5.0,
            14.5,
        ),
        2,
    )
    sbp_vals = np.round(
        np.clip(
            patient_base_sbp[pat_rep_idx] + rng.normal(0.0, 6.0, size=n_encounters),
            92.0,
            210.0,
        ),
        1,
    )
    dbp_vals = np.round(
        np.clip(
            patient_base_dbp[pat_rep_idx] + rng.normal(0.0, 4.0, size=n_encounters),
            55.0,
            125.0,
        ),
        1,
    )
    bmi_vals = np.round(
        np.clip(
            patient_base_bmi[pat_rep_idx] + rng.normal(0.0, 0.4, size=n_encounters),
            18.0,
            54.0,
        ),
        1,
    )

    obs_dates = start_ts.strftime("%Y-%m-%dT%H:%M:%SZ").to_numpy()
    obs_pats = patient_ids[pat_rep_idx]

    # HbA1c panel captured across all chronic-care pathway encounters
    has_hba1c = np.ones(n_encounters, dtype=bool)

    obs_frames = []
    obs_specs = [
        ("hba1c", hba1c_vals, has_hba1c, "laboratory"),
        ("sbp", sbp_vals, np.ones(n_encounters, dtype=bool), "vital-signs"),
        ("dbp", dbp_vals, np.ones(n_encounters, dtype=bool), "vital-signs"),
        ("bmi", bmi_vals, np.ones(n_encounters, dtype=bool), "vital-signs"),
    ]
    for key, vals, mask, cat in obs_specs:
        code, desc, units = LOINC_CODES[key]
        obs_frames.append(
            pd.DataFrame(
                {
                    "date": obs_dates[mask],
                    "patient": obs_pats[mask],
                    "encounter": enc_ids[mask],
                    "category": cat,
                    "code": code,
                    "description": desc,
                    "value": vals[mask].astype(str),
                    "units": units,
                    "type": "numeric",
                }
            )
        )
    observations_df = pd.concat(obs_frames, ignore_index=True)

    # 6. Medications table (patient-level active prescriptions; gap if non-adherent)
    # Adherent patients have active chronic prescription covering 2024-2025 with >=6 dispenses;
    # non-adherent patients have stopped/low dispenses (PDC < 80%)
    med_codes = np.array([CONDITION_MEDS[c][0] for c in primary_cond_code])
    med_descs = np.array([CONDITION_MEDS[c][1] for c in primary_cond_code])
    med_costs = np.array([CONDITION_MEDS[c][2] for c in primary_cond_code])
    dispenses = np.where(
        has_med_adherence_issue,
        rng.integers(1, 5, size=n_patients),
        rng.integers(7, 13, size=n_patients),
    )
    med_stop = np.where(has_med_adherence_issue, "2024-09-15", None)
    medications_df = pd.DataFrame(
        {
            "start": first_enc_dates,
            "stop": med_stop,
            "patient": patient_ids,
            "payer": patient_payer_id,
            "encounter": first_enc_ids,
            "code": med_codes,
            "description": med_descs,
            "base_cost": med_costs,
            "payer_coverage": np.round(
                med_costs * np.where(patient_payer_id == "PAY-06", 0.0, 0.80), 2
            ),
            "dispenses": dispenses,
            "totalcost": np.round(med_costs * dispenses, 2),
            "reasoncode": primary_cond_code,
            "reasondescription": primary_cond_desc,
        }
    )

    # 7. Procedures table (screening/monitoring procedures; ~28% missing if preventive gap)
    proc_mask = (~has_preventive_gap) | (rng.random(n_patients) < 0.45)
    proc_codes = np.array([CONDITION_PROCS[c][0] for c in primary_cond_code])[proc_mask]
    proc_descs = np.array([CONDITION_PROCS[c][1] for c in primary_cond_code])[proc_mask]
    proc_costs = np.array([CONDITION_PROCS[c][2] for c in primary_cond_code])[proc_mask]
    procedures_df = pd.DataFrame(
        {
            "start": first_enc_dates[proc_mask],
            "stop": first_enc_dates[proc_mask],
            "patient": patient_ids[proc_mask],
            "encounter": first_enc_ids[proc_mask],
            "code": proc_codes,
            "description": proc_descs,
            "base_cost": proc_costs,
            "reasoncode": primary_cond_code[proc_mask],
            "reasondescription": primary_cond_desc[proc_mask],
        }
    )

    # 8. Immunizations table
    imm_mask = (~has_preventive_gap) | (rng.random(n_patients) < 0.35)
    imm_idx = rng.choice(len(IMMUNIZATION_TYPES), size=int(imm_mask.sum()))
    immunizations_df = pd.DataFrame(
        {
            "date": first_enc_dates[imm_mask],
            "patient": patient_ids[imm_mask],
            "encounter": first_enc_ids[imm_mask],
            "code": [IMMUNIZATION_TYPES[i][0] for i in imm_idx],
            "description": [IMMUNIZATION_TYPES[i][1] for i in imm_idx],
            "base_cost": [IMMUNIZATION_TYPES[i][2] for i in imm_idx],
        }
    )

    return {
        "patients": patients_df,
        "payers": payers_df,
        "encounters": encounters_df,
        "conditions": conditions_df,
        "observations": observations_df,
        "medications": medications_df,
        "procedures": procedures_df,
        "immunizations": immunizations_df,
    }


def load_or_generate_synthea(
    raw_dir: Path,
    n_patients: int = 6500,
    n_encounters: int = 60000,
    seed: int = 42,
) -> tuple[Dict[str, pd.DataFrame], str]:
    """Load MITRE Synthea CSVs from ``raw_dir`` if present, else generate deterministically."""
    if has_raw_synthea_csvs(raw_dir):
        return load_raw_synthea_csvs(raw_dir), "mitre_synthea_raw_csv"
    return (
        generate_synthea_tables(n_patients=n_patients, n_encounters=n_encounters, seed=seed),
        "synthetic_synthea_seed42",
    )
