# Longitudinal Patient Care-Gap & Chronic Disease Pathway Cockpit

[![Synthea Clinical Cockpit CI](https://github.com/PritamPalit-official/synthea-care-gap-clinical-cockpit/actions/workflows/ci.yml/badge.svg)](https://github.com/PritamPalit-official/synthea-care-gap-clinical-cockpit/actions/workflows/ci.yml)

End-to-end MITRE Synthea EHR relational warehouse, **Pydantic v2 LOINC clinical data contracts**, **Quarter-over-Quarter Care-Gap PSI drift monitor**, Tableau Public nested LOD benchmarking engine, Care-Coordinator capacity simulator, and Streamlit clinical pathway cockpit.

## Key Clinical & Analytical Findings (Verified Cohort Metrics)

- **EHR Cohort Grain:** `60,000` longitudinal encounters across `6,500` chronic-care patients, `6` payers (`Medicare`, `Medicaid`, `BlueCross`, `UnitedHealthcare`, `Aetna`, `Self-Pay`), and `4` chronic disease pathways (`Type 2 Diabetes Mellitus`, `Essential Hypertension`, `Chronic Kidney Disease`, `COPD`), enriched with LOINC observations (`4548-4` HbA1c, `8480-6` Systolic BP, `8462-4` Diastolic BP, `39156-5` BMI), medications, procedures, and immunizations.
- **Pydantic v2 LOINC Clinical Data Contracts (`ehrmart/contracts.py`):**
  - Strict `EncounterRecord` schema enforces physiological LOINC bounds (`HbA1c` in `[3.0, 20.0]%`, `SBP` in `[60.0, 260.0] mmHg`, `DBP` in `[35.0, 160.0] mmHg`, `SBP > DBP`, `time_in_hospital >= 1`, `total_claim_cost >= 0`, `allow_inf_nan=False`), quarantining out-of-range instrument errors before cohort aggregation.
  - **Verified Audit:** `60,000 / 60,000` longitudinal encounters passed (`100.00%` pass rate, `0` quarantined errors).
- **Quarter-over-Quarter Care-Gap PSI Drift Monitor (`2025Q4` vs `2025Q1/2025Q2/2025Q3`):**
  - `Uncontrolled HbA1c` PSI = **`0.000162`** (`46.92%` in Q4 vs `47.55%` in Q1–Q3, `-0.63 pp`, **Stable**)
  - `Uncontrolled BP` PSI = **`0.000196`** (`56.02%` in Q4 vs `55.32%` in Q1–Q3, `+0.70 pp`, **Stable**)
  - `Payer Mix` PSI = **`0.000649`** across `6` payers (**Stable**)
  - Overall Max PSI = **`0.000649`** (**Stable**, well below `0.10` moderate shift and `0.25` significant drift thresholds).
- **Nested Tableau LOD vs. Naive Encounter Distortion:**
  - Across the cohort, patient-deduplicated uncontrolled HbA1c (`>= 9.0%`) is **29.06%**, whereas naive encounter averaging reports **47.62%** (**+18.56 pp distortion**) because poorly controlled patients generate more frequent repeat visits.
  - Patient-deduplicated uncontrolled BP (`>= 140/90 mmHg`) is **40.26%** vs. **54.96%** naive encounter average (**+14.70 pp distortion**).
  - By payer, repeat-visit bias ranges from **+9.49 pp** (`BlueCross`: `18.48%` nested LOD vs. `27.97%` naive) up to **+21.57 pp** (`Self-Pay`: `43.54%` nested LOD vs. `65.11%` naive) and **+21.04 pp** (`Medicaid`: `41.86%` nested LOD vs. `62.90%` naive).
  - Peak `(Payer, Condition)` distortion reaches **+25.00 pp** (`Medicaid` + `COPD`: `30.77%` patient-deduplicated vs. `55.77%` naive encounter average).
- **Risk Concentration & Care-Coordinator Simulator:**
  - Total longitudinal emergency utilization is **9,104 ER visits** (`15.17%` encounter rate; `$60,504,989.94` total claim spend; `$2,787.94` mean ER visit cost).
  - **Deciles 9–10 (Top 20% risk tier, 1,300 patients)** account for **6,092 ER visits** (`66.9%` of all ER volume), with Decile 10 averaging `6.40` ER visits per patient (`96.77%` HbA1c gap, `91.85%` BP gap).
  - At baseline staffing (**4 RN FTE**, **18 outreach calls/nurse/day**, targeting **Deciles 9–10** at 10 longitudinal touches/patient/year), the Care-Coordinator Capacity Simulator projects **1,705.8 preventable ER visits avoided** and **$4,755,659.79 in annual payer cost savings** (`13.12 ER visits avoided per 100 calls`).

## Architecture, Code Quality & Scheduled CI

- **Architecture Decision Records:** See [docs/ADR.md](docs/ADR.md) for ADRs covering encounter-grain nested LOD deduplication, Pydantic v2 LOINC data contracts, and Care-Gap PSI governance.
- **Linters & Coverage (Verified):**
  - `ruff check .` — **0 errors** (`pyproject.toml`)
  - `sqlfluff lint sql/prep_synthea_episodes.sql` — **0 violations** (`.sqlfluff`, `dialect = duckdb`)
  - `pytest -v --cov=ehrmart --cov-report=term-missing` — **8/8 passing**, **94.38%** statement coverage across `ehrmart`
- **Scheduled CI:** `.github/workflows/ci.yml` runs on every push/PR to `main` and weekly via `schedule: - cron: '0 6 * * 1'`.

## Nested Tableau Public LOD Specification

```tableau
{ FIXED [Payer_Name], [Condition_Code] :
    AVG(
        { INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag]) }
    )
}
```

See [tableau/synthea_tableau_lod_spec.md](tableau/synthea_tableau_lod_spec.md) for full Tableau Public calculated fields, parameter formulas (`p_Outreach_Calls_Per_Nurse_Day`, `p_Target_High_Risk_Decile`), and 4-zone dashboard layout.

## Visual Summary

| Nested LOD vs. Naive Encounter Gap | Chronic Pathway Care-Gap Matrix |
|---|---|
| ![Nested LOD vs Naive Payer Gap](images/01_nested_lod_vs_naive_payer_gap.png) | ![Condition Care-Gap Matrix](images/02_condition_care_gap_heatmap.png) |

| Risk Decile ER Concentration | Care-Coordinator Capacity Simulator |
|---|---|
| ![Risk Decile ER Burden](images/03_risk_decile_er_burden.png) | ![Care-Coordinator Capacity Simulator](images/04_care_coordinator_capacity_simulator.png) |

| LOINC Data Contracts & Care-Gap PSI Drift |
|---|
| ![LOINC Contract and PSI Drift](images/05_loinc_contract_and_psi_drift.png) |

## Repository Structure

```text
synthea-care-gap-clinical-cockpit/
├── .github/workflows/ci.yml        # Scheduled & push CI (ruff, sqlfluff, pipeline, pytest-cov)
├── .sqlfluff                       # DuckDB SQL linter configuration
├── assets/readout_snapshot.json    # Verified cohort, LOD, contract audit, PSI, and simulator metrics
├── data/
│   ├── raw/                        # Optional MITRE Synthea CSV drop-in folder
│   └── export/                     # Episode & summary CSV extracts for Tableau Public
├── docs/ADR.md                     # Architecture Decision Records (LOD, LOINC Contracts, PSI Drift)
├── ehrmart/
│   ├── generator.py                # MITRE Synthea CSV loader & deterministic seed=42 generator
│   ├── contracts.py                # Pydantic v2 EncounterRecord contract & Care-Gap PSI monitor
│   ├── analytics.py                # DuckDB SQL runner, nested LOD verifier & capacity simulator
│   ├── charts.py                   # Publication-grade matplotlib cockpit charts
│   └── pipeline.py                 # End-to-end warehouse, contract audit, PSI & artifact orchestrator
├── images/                         # Generated PNG visualizations (Charts 01–05)
├── sql/prep_synthea_episodes.sql   # DuckDB clinical episode & LOD SQL transformations
├── tableau/synthea_tableau_lod_spec.md
├── tests/test_synthea_cockpit.py   # Pytest verification (LOINC contracts, PSI, nested LOD, simulator)
├── app.py                          # 5-tab Streamlit EHR Pathway, Contracts & PSI Cockpit
├── pyproject.toml                  # Ruff, pytest, and coverage configuration
├── pytest.ini
└── requirements.txt
```

## Quickstart

```bash
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 1. Build DuckDB warehouse, run LOINC contracts & PSI monitor, export snapshot & charts
python -m ehrmart.pipeline

# 2. Run Python & DuckDB SQL linters
ruff check .
sqlfluff lint sql/prep_synthea_episodes.sql

# 3. Run verification tests with coverage (8/8 passing, 94.38% coverage)
pytest -v --cov=ehrmart --cov-report=term-missing

# 4. Launch interactive 5-tab Streamlit EHR Cockpit
streamlit run app.py
```

*Note:* Drop official MITRE Synthea CSV exports (`patients.csv`, `encounters.csv`, `conditions.csv`, `medications.csv`, `observations.csv`, `procedures.csv`, `payers.csv`, `immunizations.csv`) into `data/raw/` to run the exact same DuckDB SQL pipeline and Pydantic LOINC contracts on external Synthea exports.
