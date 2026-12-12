# Tableau Public Nested LOD & Care-Coordinator Parameter Specification

**Workbook Target:** Synthea Longitudinal Patient Care-Gap & Chronic Disease Pathway Cockpit  
**Data Grain:** Encounter / Clinical Episode (`data/export/synthea_clinical_episodes.csv`, 60,000 rows across 6,500 chronic-care patients)

---

## 1. Why Naive Encounter Averages Distort Quality Benchmarks

In longitudinal ambulatory EHR data, poorly controlled chronic-care patients (e.g., `HbA1c >= 9.0%` or `BP >= 140/90 mmHg`) return to clinics, urgent care, and emergency departments 2.3x to 4.1x more frequently than well-controlled patients.

When a Tableau sheet is built directly on encounter-grain data using a naive average:

```tableau
// NAIVE ENCOUNTER AVERAGE (BIASED TOWARD HIGH-UTILIZATION REPEAT VISITORS)
AVG([Uncontrolled_HbA1c_Flag])
```

a single uncontrolled patient with 22 longitudinal encounters is counted **22 times**, whereas a controlled patient with 4 routine visits is counted **4 times**. This artificially inflates HEDIS / CMS Star quality gap rates by **+10 to +19 percentage points** across payers and chronic conditions.

---

## 2. Canonical Patient-Deduplicated Nested LOD Calculations

To compute true **patient-level prevalence** inside an encounter-grain Tableau Public extract without pre-aggregating away encounter-level pathway drilldowns, nest `INCLUDE [Patient_ID]` inside `FIXED [Payer_Name], [Condition_Code]`:

### A. Uncontrolled HbA1c (>= 9.0%, LOINC `4548-4`) — Nested LOD
```tableau
// Calc: Patient-Deduplicated Uncontrolled HbA1c Rate (Nested LOD)
{ FIXED [Payer_Name], [Condition_Code] :
    AVG(
        { INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag]) }
    )
}
```

### B. Uncontrolled Blood Pressure (>= 140/90 mmHg, LOINC `8480-6` / `8462-4`) — Nested LOD
```tableau
// Calc: Patient-Deduplicated Uncontrolled BP Rate (Nested LOD)
{ FIXED [Payer_Name], [Condition_Code] :
    AVG(
        { INCLUDE [Patient_ID] : MAX([Uncontrolled_BP_Flag]) }
    )
}
```

### C. Repeat-Visit Benchmark Distortion (Percentage Points)
```tableau
// Calc: Naive Encounter Distortion (pp)
(
    AVG([Uncontrolled_HbA1c_Flag])
    - [Patient-Deduplicated Uncontrolled HbA1c Rate (Nested LOD)]
) * 100
```

### How It Works in Tableau's Order of Operations
1. The inner `{ INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag]) }` collapses all longitudinal encounters for each patient within the slice into a binary `0/1` patient-ever-uncontrolled indicator.
2. The outer `{ FIXED [Payer_Name], [Condition_Code] : AVG(...) }` averages those unique patient indicators across each `(Payer, Condition)` cohort, matching `SELECT AVG(pat_max_flag) FROM (...) GROUP BY payer_name, condition_code` in DuckDB SQL.

---

## 3. Care-Coordinator Capacity Parameter Simulator (Tableau Parameters)

### Parameters
| Parameter Name | Data Type | Range / Allowed Values | Default | Clinical Purpose |
|---|---|---|---|---|
| `p_Outreach_Calls_Per_Nurse_Day` | Integer | `8` to `36` (step `2`) | `18` | Daily nurse care-coordinator outreach cadence |
| `p_Target_High_Risk_Decile` | Integer | `7` to `10` (List: 10=Top 10%, 9=Top 20%, 8=Top 30%, 7=Top 40%) | `9` | Minimum risk decile eligible for triage outreach |
| `p_Care_Coordinator_FTE` | Integer | `2` to `12` | `4` | Active RN care-coordinator headcount |
| `p_ER_Reduction_Lift` | Float | `0.15` to `0.40` | `0.28` | Relative reduction in preventable ER visits |

### Calculated Fields
```tableau
// 1. Annual Nurse Outreach Capacity (250 working days/yr)
[p_Outreach_Calls_Per_Nurse_Day] * [p_Care_Coordinator_FTE] * 250

// 2. Eligible High-Risk Patient Flag
IF [Patient_Risk_Decile] >= [p_Target_High_Risk_Decile] THEN 1 ELSE 0 END

// 3. Risk-Ranked Patient Priority Order (Table Calc on Patient_ID grain)
INDEX() // Sorted DESC by [Patient_Risk_Decile], [Patient_Risk_Score]

// 4. Engaged Patient Within Capacity (10 longitudinal touchpoints per engaged patient/year)
IF [Eligible High-Risk Patient Flag] = 1
   AND INDEX() <= INT([Annual Nurse Outreach Capacity] / 10)
THEN 1 ELSE 0 END

// 5. Projected Preventable ER Visits Avoided
SUM(
    IF [Engaged Patient Within Capacity] = 1
    THEN { FIXED [Patient_ID] : SUM([ER_Visit_Flag]) } * [p_ER_Reduction_Lift]
    ELSE 0 END
)

// 6. Projected Payer Cost Savings ($)
[Projected Preventable ER Visits Avoided] * [Cohort Mean ER Claim Cost ($)]
```

---

## 4. Recommended Tableau Public Dashboard Layout (4-Zone Cockpit)
1. **Top KPI Ribbon:** Unique Chronic Patients (`6,500`), Longitudinal Encounters (`60,000`), Patient-Deduplicated HbA1c Gap vs. Naive Encounter Average, Projected ER Visits Avoided, Projected Cost Savings.
2. **Left Zone — Nested LOD Benchmark Dumbbell:** Payer × Condition comparison of `Nested LOD` vs. `Naive Encounter Avg` with distortion callouts (`+pp`).
3. **Center Zone — Chronic Pathway Heatmap:** LOINC `4548-4` (HbA1c), `8480-6`/`8462-4` (BP), Medication Adherence Gap, Preventive Screening Gap, and ER Visit Rate across conditions.
4. **Right Zone — Care-Coordinator Capacity Simulator:** Interactive parameter controls (`p_Outreach_Calls_Per_Nurse_Day`, `p_Target_High_Risk_Decile`) driving real-time capacity utilization, ER avoidance, and payer ROI curves.
