-- MITRE Synthea Longitudinal Clinical Episode & Care-Gap Warehouse Model
-- Transforms 8 normalized Synthea tables into an encounter-grain episode mart
-- with LOINC observation pivots, HEDIS-style glycemic/BP care-gap flags,
-- medication adherence gaps, preventive screening gaps, ER utilization, and
-- patient-level risk deciles for Tableau Public nested LOD benchmarking.

CREATE OR REPLACE TABLE clinical_episodes AS
WITH obs_pivot AS (
    SELECT
        encounter AS encounter_id,
        MAX(CASE WHEN code = '4548-4' THEN TRY_CAST(value AS DOUBLE) END) AS hba1c_pct,
        MAX(CASE WHEN code = '8480-6' THEN TRY_CAST(value AS DOUBLE) END) AS systolic_bp_mmhg,
        MAX(CASE WHEN code = '8462-4' THEN TRY_CAST(value AS DOUBLE) END) AS diastolic_bp_mmhg,
        MAX(CASE WHEN code = '39156-5' THEN TRY_CAST(value AS DOUBLE) END) AS bmi_kg_m2
    FROM raw_observations
    WHERE code IN ('4548-4', '8480-6', '8462-4', '39156-5')
    GROUP BY encounter
),

patient_conditions AS (
    SELECT
        patient AS patient_id,
        FIRST(code ORDER BY start ASC, code ASC) AS primary_condition_code,
        FIRST(description ORDER BY start ASC, code ASC) AS primary_condition_name,
        COUNT(DISTINCT code) AS comorbidity_count
    FROM raw_conditions
    GROUP BY patient
),

patient_med_adherence AS (
    SELECT
        patient AS patient_id,
        COUNT(*) AS med_order_count,
        COALESCE(MAX(TRY_CAST(dispenses AS DOUBLE)), 0) AS max_dispenses,
        MAX(CASE WHEN stop IS NOT NULL AND TRIM(CAST(stop AS VARCHAR)) <> '' THEN 1 ELSE 0 END) AS has_stopped_rx
    FROM raw_medications
    GROUP BY patient
),

patient_procedures AS (
    SELECT
        patient AS patient_id,
        COUNT(*) AS procedure_count
    FROM raw_procedures
    GROUP BY patient
),

patient_immunizations AS (
    SELECT
        patient AS patient_id,
        COUNT(*) AS immunization_count
    FROM raw_immunizations
    GROUP BY patient
),

base_episodes AS (
    SELECT
        e.id AS encounter_id,
        e.patient AS patient_id,
        e.payer AS payer_id,
        COALESCE(pay.name, 'Self-Pay') AS payer_name,
        TRY_CAST(SUBSTR(CAST(e.start AS VARCHAR), 1, 10) AS DATE) AS encounter_date,
        STRFTIME(TRY_CAST(SUBSTR(CAST(e.start AS VARCHAR), 1, 10) AS DATE), '%Y-%m') AS encounter_month,
        LOWER(COALESCE(e.encounterclass, 'ambulatory')) AS encounter_class,
        GREATEST(
            1,
            CAST(
                DATE_DIFF(
                    'day',
                    TRY_CAST(SUBSTR(CAST(e.start AS VARCHAR), 1, 10) AS DATE),
                    TRY_CAST(SUBSTR(CAST(e.stop AS VARCHAR), 1, 10) AS DATE)
                ) AS INTEGER
            ) + 1
        ) AS time_in_hospital,
        DATE_DIFF(
            'year',
            TRY_CAST(SUBSTR(CAST(p.birthdate AS VARCHAR), 1, 10) AS DATE),
            TRY_CAST(SUBSTR(CAST(e.start AS VARCHAR), 1, 10) AS DATE)
        ) AS age_years,
        COALESCE(p.gender, 'U') AS gender,
        COALESCE(p.race, 'unknown') AS race,
        COALESCE(p.ethnicity, 'unknown') AS ethnicity,
        COALESCE(p.city, 'Unknown') AS city,
        COALESCE(CAST(e.reasoncode AS VARCHAR), pc.primary_condition_code, '44054006') AS condition_code,
        COALESCE(e.reasondescription, pc.primary_condition_name, 'Type 2 Diabetes Mellitus') AS condition_name,
        COALESCE(pc.comorbidity_count, 1) AS comorbidity_count,
        obs.hba1c_pct,
        obs.systolic_bp_mmhg,
        obs.diastolic_bp_mmhg,
        obs.bmi_kg_m2,
        CASE
            WHEN obs.hba1c_pct IS NOT NULL AND obs.hba1c_pct >= 9.0 THEN 1
            ELSE 0
        END AS uncontrolled_hba1c_flag,
        CASE
            WHEN
                (obs.systolic_bp_mmhg IS NOT NULL AND obs.systolic_bp_mmhg >= 140.0)
                OR (obs.diastolic_bp_mmhg IS NOT NULL AND obs.diastolic_bp_mmhg >= 90.0)
                THEN 1
            ELSE 0
        END AS uncontrolled_bp_flag,
        CASE
            WHEN
                COALESCE(pm.med_order_count, 0) = 0
                OR COALESCE(pm.max_dispenses, 0) < 6
                OR COALESCE(pm.has_stopped_rx, 0) = 1
                THEN 1
            ELSE 0
        END AS med_adherence_gap_flag,
        CASE
            WHEN
                COALESCE(pp.procedure_count, 0) = 0
                OR COALESCE(pi.immunization_count, 0) = 0
                THEN 1
            ELSE 0
        END AS preventive_care_gap_flag,
        CASE
            WHEN LOWER(COALESCE(e.encounterclass, '')) = 'emergency' THEN 1
            ELSE 0
        END AS er_visit_flag,
        CASE
            WHEN LOWER(COALESCE(e.encounterclass, '')) = 'inpatient' THEN 1
            ELSE 0
        END AS inpatient_visit_flag,
        COALESCE(TRY_CAST(e.base_encounter_cost AS DOUBLE), 0.0) AS base_encounter_cost,
        COALESCE(TRY_CAST(e.total_claim_cost AS DOUBLE), 0.0) AS total_claim_cost,
        COALESCE(TRY_CAST(e.payer_coverage AS DOUBLE), 0.0) AS payer_coverage
    FROM raw_encounters AS e
    LEFT JOIN raw_patients AS p
        ON e.patient = p.id
    LEFT JOIN raw_payers AS pay
        ON e.payer = pay.id
    LEFT JOIN obs_pivot AS obs
        ON e.id = obs.encounter_id
    LEFT JOIN patient_conditions AS pc
        ON e.patient = pc.patient_id
    LEFT JOIN patient_med_adherence AS pm
        ON e.patient = pm.patient_id
    LEFT JOIN patient_procedures AS pp
        ON e.patient = pp.patient_id
    LEFT JOIN patient_immunizations AS pi
        ON e.patient = pi.patient_id
),

patient_risk AS (
    SELECT
        patient_id,
        (
            2.6 * MAX(uncontrolled_hba1c_flag)
            + 2.1 * MAX(uncontrolled_bp_flag)
            + 1.8 * MAX(med_adherence_gap_flag)
            + 0.9 * MAX(preventive_care_gap_flag)
            + 1.4 * SUM(er_visit_flag)
            + 0.12 * COUNT(*)
            + 0.5 * MAX(comorbidity_count)
            + 0.015 * COALESCE(MAX(age_years), 55)
        ) AS patient_risk_score
    FROM base_episodes
    GROUP BY patient_id
),

patient_deciles AS (
    SELECT
        patient_id,
        ROUND(patient_risk_score, 3) AS patient_risk_score,
        NTILE(10) OVER (ORDER BY patient_risk_score ASC, patient_id ASC) AS patient_risk_decile
    FROM patient_risk
)

SELECT
    b.*,
    (
        b.uncontrolled_hba1c_flag
        + b.uncontrolled_bp_flag
        + b.med_adherence_gap_flag
        + b.preventive_care_gap_flag
    ) AS clinical_care_gap_count,
    CASE
        WHEN (
            b.uncontrolled_hba1c_flag
            + b.uncontrolled_bp_flag
            + b.med_adherence_gap_flag
            + b.preventive_care_gap_flag
        ) > 0 THEN 1
        ELSE 0
    END AS any_care_gap_flag,
    pd.patient_risk_score,
    pd.patient_risk_decile
FROM base_episodes AS b
INNER JOIN patient_deciles AS pd
    ON b.patient_id = pd.patient_id;

-- Patient-level risk & care-gap cohort grain (1 row per patient)
CREATE OR REPLACE TABLE patient_cohort_summary AS
SELECT
    patient_id,
    ANY_VALUE(payer_name) AS payer_name,
    ANY_VALUE(condition_code) AS condition_code,
    ANY_VALUE(condition_name) AS condition_name,
    MAX(age_years) AS age_years,
    ANY_VALUE(gender) AS gender,
    MAX(comorbidity_count) AS comorbidity_count,
    COUNT(*) AS encounter_count,
    MAX(hba1c_pct) AS max_hba1c_pct,
    ROUND(AVG(hba1c_pct), 2) AS avg_hba1c_pct,
    MAX(systolic_bp_mmhg) AS max_sbp_mmhg,
    MAX(diastolic_bp_mmhg) AS max_dbp_mmhg,
    MAX(uncontrolled_hba1c_flag) AS patient_uncontrolled_hba1c_flag,
    MAX(uncontrolled_bp_flag) AS patient_uncontrolled_bp_flag,
    MAX(med_adherence_gap_flag) AS patient_med_adherence_gap_flag,
    MAX(preventive_care_gap_flag) AS patient_preventive_gap_flag,
    SUM(er_visit_flag) AS er_visit_count,
    SUM(CASE WHEN er_visit_flag = 1 THEN total_claim_cost ELSE 0.0 END) AS er_claim_cost_usd,
    SUM(total_claim_cost) AS total_claim_cost_usd,
    MAX(patient_risk_score) AS patient_risk_score,
    MAX(patient_risk_decile) AS patient_risk_decile
FROM clinical_episodes
GROUP BY patient_id;

-- Nested LOD vs Naive Encounter Benchmark Table
-- Tableau: {FIXED [Payer_Name], [Condition_Code] : AVG({INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag])})}
CREATE OR REPLACE TABLE payer_condition_lod_benchmarks AS
WITH patient_payer_cond AS (
    SELECT
        payer_name,
        condition_code,
        condition_name,
        patient_id,
        MAX(uncontrolled_hba1c_flag) AS pat_max_hba1c_flag,
        MAX(uncontrolled_bp_flag) AS pat_max_bp_flag,
        MAX(med_adherence_gap_flag) AS pat_med_gap_flag,
        COUNT(*) AS pat_encounters_in_slice,
        SUM(er_visit_flag) AS pat_er_visits
    FROM clinical_episodes
    GROUP BY payer_name, condition_code, condition_name, patient_id
),

nested_lod AS (
    SELECT
        payer_name,
        condition_code,
        condition_name,
        COUNT(DISTINCT patient_id) AS unique_patients,
        AVG(pat_max_hba1c_flag) AS nested_lod_hba1c_rate,
        AVG(pat_max_bp_flag) AS nested_lod_bp_rate,
        AVG(pat_med_gap_flag) AS nested_lod_med_gap_rate,
        AVG(pat_encounters_in_slice) AS avg_visits_per_patient
    FROM patient_payer_cond
    GROUP BY payer_name, condition_code, condition_name
),

naive_enc AS (
    SELECT
        payer_name,
        condition_code,
        COUNT(*) AS total_encounters,
        AVG(uncontrolled_hba1c_flag) AS naive_enc_hba1c_rate,
        AVG(uncontrolled_bp_flag) AS naive_enc_bp_rate,
        AVG(er_visit_flag) AS encounter_er_rate,
        SUM(er_visit_flag) AS total_er_visits,
        SUM(total_claim_cost) AS total_claim_cost_usd
    FROM clinical_episodes
    GROUP BY payer_name, condition_code
)

SELECT
    n.payer_name,
    n.condition_code,
    n.condition_name,
    n.unique_patients,
    e.total_encounters,
    ROUND(n.avg_visits_per_patient, 2) AS avg_visits_per_patient,
    ROUND(n.nested_lod_hba1c_rate * 100.0, 2) AS nested_lod_hba1c_pct,
    ROUND(e.naive_enc_hba1c_rate * 100.0, 2) AS naive_encounter_hba1c_pct,
    ROUND((e.naive_enc_hba1c_rate - n.nested_lod_hba1c_rate) * 100.0, 2) AS hba1c_naive_distortion_pp,
    ROUND(n.nested_lod_bp_rate * 100.0, 2) AS nested_lod_bp_pct,
    ROUND(e.naive_enc_bp_rate * 100.0, 2) AS naive_encounter_bp_pct,
    ROUND((e.naive_enc_bp_rate - n.nested_lod_bp_rate) * 100.0, 2) AS bp_naive_distortion_pp,
    ROUND(n.nested_lod_med_gap_rate * 100.0, 2) AS patient_med_gap_pct,
    ROUND(e.encounter_er_rate * 100.0, 2) AS er_visit_rate_pct,
    e.total_er_visits,
    ROUND(e.total_claim_cost_usd, 2) AS total_claim_cost_usd
FROM nested_lod AS n
INNER JOIN naive_enc AS e
    ON
        n.payer_name = e.payer_name
        AND n.condition_code = e.condition_code
ORDER BY n.payer_name, n.condition_code;
