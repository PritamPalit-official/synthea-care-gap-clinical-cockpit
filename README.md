# Longitudinal Patient Care-Gap & Chronic Disease Pathway Cockpit

[![Synthea Clinical Cockpit CI](https://github.com/PritamPalit-official/synthea-care-gap-clinical-cockpit/actions/workflows/ci.yml/badge.svg)](https://github.com/PritamPalit-official/synthea-care-gap-clinical-cockpit/actions/workflows/ci.yml)
[![Interactive Clinical Portal](https://img.shields.io/badge/GitHub%20Pages-Live%20Clinical%20Portal-0F766E)](https://pritampalit-official.github.io/synthea-care-gap-clinical-cockpit/)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-2563EB)](https://www.python.org/downloads/release/python-3119/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Containerized%20API-059669)](api.py)

End-to-end MITRE Synthea EHR relational warehouse, **Real MITRE Synthea CSV Bundle Loader**, **Pydantic v2 LOINC clinical data contracts**, **Quarter-over-Quarter Care-Gap PSI drift monitor**, **Tableau XML Workbook (`.twb`)** with nested `{FIXED}/{INCLUDE}` LODs, **FastAPI + Docker microservice**, **Interactive GitHub Pages Clinical Portal**, and **Streamlit clinical pathway cockpit**.

**Live Tableau Public Dashboard:** [https://public.tableau.com/app/profile/pritam.palit/viz/synthea_care_gap_cockpit/SyntheaCare-GapClinicalCockpit](https://public.tableau.com/app/profile/pritam.palit/viz/synthea_care_gap_cockpit/SyntheaCare-GapClinicalCockpit)  
**Live Streamlit Cockpit:** [https://le2dmtj8tfqccgaxxspqcb.streamlit.app/](https://le2dmtj8tfqccgaxxspqcb.streamlit.app/)  
**Live Clinical Portal (GitHub Pages):** [https://pritampalit-official.github.io/synthea-care-gap-clinical-cockpit/](https://pritampalit-official.github.io/synthea-care-gap-clinical-cockpit/)

![Synthea Care-Gap Clinical Cockpit Walkthrough](images/demo.gif)

## Key Clinical & Analytical Findings (Verified Cohort Metrics)

- **EHR Cohort Grain:** `60,000` longitudinal encounters across `6,500` chronic-care patients, `6` payers (`Medicare`, `Medicaid`, `BlueCross`, `UnitedHealthcare`, `Aetna`, `Self-Pay`), and `4` chronic disease pathways (`Type 2 Diabetes Mellitus`, `Essential Hypertension`, `Chronic Kidney Disease`, `COPD`), enriched with LOINC observations (`4548-4` HbA1c, `8480-6` Systolic BP, `8462-4` Diastolic BP, `39156-5` BMI), medications, procedures, and immunizations.
- **Pydantic v2 LOINC Clinical Data Contracts (`ehrmart/contracts.py`):**
  - Strict `EncounterRecord` schema enforces physiological LOINC bounds (`HbA1c` in `[3.0, 20.0]%`, `SBP` in `[60.0, 260.0] mmHg`, `DBP` in `[35.0, 160.0] mmHg`, `SBP > DBP`, `time_in_hospital >= 1`, `total_claim_cost >= 0`, `allow_inf_nan=False`), quarantining out-of-range instrument errors before cohort aggregation.
  - **Verified Audit:** `60,000 / 60,000` longitudinal encounters passed (`100.0%` pass rate, `0` quarantined errors).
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
  - At baseline staffing (**4 RN FTE**, **18 outreach calls/nurse/day**, targeting **Deciles 9–10** at 10 longitudinal touches/patient/year), the Care-Coordinator Capacity Simulator projects **1,705.8 preventable ER visits avoided** and **$4,755,659.79 (`$4.76M`) in annual payer cost savings** (`13.12 ER visits avoided per 100 calls`).

## Real MITRE Synthea CSV Mode & Printable Clinical Audit Report

- **MITRE Synthea Bundle Loader (`ehrmart/synthea_loader.py`):** Ingests standard MITRE Synthea exports (`patients.csv`, `encounters.csv`, `observations.csv`, `conditions.csv`, plus optional `payers.csv`, `medications.csv`, `procedures.csv`, `immunizations.csv`), normalizes uppercase/mixed-case headers, maps LOINC observations (`4548-4` HbA1c, `8480-6` Systolic BP, `8462-4` Diastolic BP, `39156-5` BMI), runs the DuckDB clinical episode mart, and validates every encounter through `EncounterRecord`.
- **Interactive CSV Upload & Audit Export (`app.py` & `ehrmart/report.py`):** Switch the Streamlit sidebar to **Upload MITRE Synthea CSV Bundle** to analyze external Synthea datasets live and export a self-contained, print-ready **Clinical Audit HTML Report** (`assets/clinical_audit_report.html`).

## Tableau Workbook (`.twb`) & Nested LOD Specification

- **Tableau XML Workbook:** [tableau/synthea_care_gap_cockpit.twb](tableau/synthea_care_gap_cockpit.twb) (validated via Python `xml.etree.ElementTree`) connects to `data/export/synthea_clinical_episodes.csv` and implements:

```tableau
{ FIXED [payer_name], [condition_code] :
    AVG(
        { INCLUDE [patient_id] : MAX([uncontrolled_hba1c_flag]) }
    )
}
```

- **Nurse Capacity Parameters:** `p_Outreach_Calls_Per_Nurse_Day` (8–36, default `18`), `p_Target_High_Risk_Decile` (6–10, default `9`), `p_Care_Coordinator_FTE` (2–12, default `4`), and `p_ER_Reduction_Lift` (0.15–0.40, default `0.28`).
- See [tableau/synthea_tableau_lod_spec.md](tableau/synthea_tableau_lod_spec.md) for the complete 4-zone dashboard specification.

## FastAPI Microservice, Telemetry & Docker Container

`api.py` exposes production clinical endpoints with structured JSON request/latency logging (`X-Request-ID`, `X-Process-Time-Ms`):

| Endpoint | Method | Purpose |
|---|---|---|
| `/health` | `GET` | Liveness/readiness check with cohort grain (`6,500` patients / `60,000` encounters) |
| `/metrics` | `GET` | Service telemetry (uptime, request counts, avg latency) & clinical governance gauges |
| `/cohort/care-gap` | `GET` | Cohort KPIs, payer benchmarks, and filterable Nested LOD vs. Naive slices (`?payer_name=&condition_code=`) |
| `/simulate/outreach-roi` | `POST` | Interactive Care-Coordinator outreach capacity & payer ROI simulation |
| `/monitoring/contracts` | `GET` | `EncounterRecord` LOINC contract bounds, pass rate, and QoQ PSI drift trajectory |

```bash
# Run FastAPI microservice locally
uvicorn api:app --host 127.0.0.1 --port 8000

# Build and smoke-test Docker container
docker build -t synthea-cockpit:latest .
docker run -d --name cockpit -p 8000:8000 synthea-cockpit:latest
curl -f http://127.0.0.1:8000/health
curl -f http://127.0.0.1:8000/cohort/care-gap
```

## Scale Benchmark (`ehrmart/benchmark.py`)

Measured end-to-end across synthetic Synthea table generation, DuckDB SQL warehouse transformation, Pydantic v2 `EncounterRecord` contract validation, and Care-Gap PSI monitoring (`assets/benchmark_results.json`):

| Patients | Encounters | DuckDB SQL | LOINC Contracts | Total Time | Throughput | Peak Memory |
|---:|---:|---:|---:|---:|---:|---:|
| `1,083` | `10,000` | `1.523s` | `0.952s` | `6.436s` | `1,553.9 enc/s` | `44.56 MB` |
| `6,500` | `60,000` | `2.961s` | `4.610s` | `28.294s` | `2,120.6 enc/s` | `266.08 MB` |
| `16,250` | `150,000` | `6.657s` | `14.518s` | `75.973s` | `1,974.4 enc/s` | `665.05 MB` |

## Architecture, Code Quality & CI/CD

- **Architecture Decision Records:** See [docs/ADR.md](docs/ADR.md) for ADRs covering encounter-grain nested LOD deduplication, Pydantic v2 LOINC data contracts, and Care-Gap PSI governance.
- **Verified Quality Gates:**
  - `ruff check .` — **0 errors** (`pyproject.toml`)
  - `sqlfluff lint sql/prep_synthea_episodes.sql` — **0 violations** (`.sqlfluff`, `dialect = duckdb`)
  - `bandit -r ehrmart api.py app.py -ll` — **0 medium/high issues**
  - `pytest -v --cov=ehrmart --cov-report=term-missing` — **13/13 passing**, **93.87%** statement coverage across `ehrmart`
- **CI/CD Pipelines (`.github/workflows/ci.yml`):**
  1. `lint-and-test`: Ruff, SQLFluff, Bandit, full EHR pipeline, multi-scale benchmark, and Pytest coverage.
  2. `container-smoke`: Builds `Dockerfile`, boots container, and verifies `/health`, `/cohort/care-gap`, `/metrics`, and `/monitoring/contracts`.
  3. `deploy-pages`: Publishes interactive Plotly clinical portal (`site/index.html`) and downloadable audit report to GitHub Pages.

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
├── .github/workflows/ci.yml              # CI/CD: lint-and-test, container-smoke, deploy-pages
├── .dockerignore                         # Lean Docker build context
├── .sqlfluff                             # DuckDB SQL linter configuration
├── Dockerfile                            # Production non-root FastAPI container
├── api.py                                # FastAPI microservice with JSON logging & telemetry
├── app.py                                # 5-tab Streamlit Cockpit + CSV upload + HTML Audit export
├── assets/
│   ├── readout_snapshot.json             # Verified cohort, LOD, contract audit, PSI & simulator metrics
│   ├── benchmark_results.json            # Multi-scale throughput benchmark results
│   └── clinical_audit_report.html        # Printable clinical audit HTML report
├── data/
│   ├── raw/                              # Optional MITRE Synthea CSV drop-in folder
│   └── export/                           # Episode & summary CSV extracts for Tableau
├── docs/ADR.md                           # Architecture Decision Records
├── ehrmart/
│   ├── generator.py                      # MITRE Synthea CSV loader & deterministic seed=42 generator
│   ├── synthea_loader.py                 # Real MITRE Synthea bundle uploader & LOINC mapper
│   ├── contracts.py                      # Pydantic v2 EncounterRecord contract & Care-Gap PSI monitor
│   ├── analytics.py                      # DuckDB SQL runner, nested LOD verifier & capacity simulator
│   ├── report.py                         # Self-contained printable Clinical Audit HTML generator
│   ├── charts.py                         # Publication-grade matplotlib cockpit charts
│   ├── demo_gif.py                       # Animated walkthrough GIF generator
│   ├── benchmark.py                      # Multi-scale latency & memory benchmark
│   ├── portal.py                         # Static GitHub Pages Plotly portal builder
│   └── pipeline.py                       # End-to-end warehouse, contract audit, PSI & artifact orchestrator
├── images/                               # Generated PNG charts (01–05) + demo.gif
├── site/                                 # GitHub Pages portal (index.html + clinical_audit_report.html)
├── sql/prep_synthea_episodes.sql         # DuckDB clinical episode & LOD SQL transformations
├── tableau/
│   ├── synthea_care_gap_cockpit.twb      # Valid Tableau XML workbook with nested LODs & parameters
│   └── synthea_tableau_lod_spec.md       # Full Tableau Public calculation & layout spec
├── tests/test_synthea_cockpit.py         # 13-test verification suite (93.87% coverage)
├── pyproject.toml                        # Ruff, pytest, and coverage configuration
└── requirements.txt
```

## Quickstart

```bash
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 1. Build DuckDB warehouse, run LOINC contracts & PSI monitor, export snapshot, audit HTML & charts
python -m ehrmart.pipeline

# 2. Run linters, security scan, and tests (13/13 passing, 93.87% coverage)
ruff check .
sqlfluff lint sql/prep_synthea_episodes.sql
bandit -r ehrmart api.py app.py -ll
pytest -v --cov=ehrmart --cov-report=term-missing

# 3. Launch interactive 5-tab Streamlit EHR Cockpit or FastAPI Microservice
streamlit run app.py
uvicorn api:app --reload
```
