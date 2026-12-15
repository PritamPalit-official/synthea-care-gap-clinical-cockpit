# Architecture Decision Record (ADR) — Synthea Care-Gap Clinical Cockpit

## ADR-001: Encounter-Grain Warehouse + Nested Tableau LOD (`FIXED` / `INCLUDE`) Deduplication

- **Status:** Accepted
- **Context:** Longitudinal ambulatory EHR encounters exhibit heavy repeat-visit utilization skew: poorly controlled chronic-care patients (`HbA1c >= 9.0%` or `BP >= 140/90 mmHg`) generate 2.3x–4.1x more visits than controlled peers. Computing naive encounter averages (`AVG(Flag)`) over encounter-grain tables double-counts high-utilization patients and systematically inflates HEDIS / CMS Star care-gap benchmarks.
- **Decision:** Model the warehouse at **encounter grain** (`clinical_episodes` in DuckDB) while computing payer-by-condition benchmarks via a two-stage nested LOD equivalent:
  - **Tableau Public LOD:** `{FIXED [Payer_Name], [Condition_Code] : AVG({INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag])})}`
  - **DuckDB SQL:** Inner `GROUP BY payer_name, condition_code, condition_name, patient_id` taking `MAX(flag)`, followed by outer `GROUP BY payer_name, condition_code, condition_name` taking `AVG(pat_max_flag)`.
- **Consequences:** Preserves full encounter-level drilldowns (ER utilization, clinical vitals, timestamps, cost) while eliminating repeat-visit bias (+18.56 pp overall HbA1c distortion; up to +25.00 pp in `Medicaid` + `COPD`) and maintaining exact mathematical parity between DuckDB SQL, Pandas (`compute_nested_lod_benchmarks`), and Tableau Public.

---

## ADR-002: Strict Pydantic v2 LOINC Data Contracts & Quarantine Isolation

- **Status:** Accepted
- **Context:** External MITRE Synthea CSV drops or upstream HL7/FHIR lab feeds can introduce instrument glitches, unit-conversion errors (e.g., `HbA1c = 45.0%`), impossible blood pressures (`SBP <= DBP` or `DBP = 15 mmHg`), zero-day stays, or negative claim adjustments.
- **Decision:** Enforce a strict **Pydantic v2** schema (`EncounterRecord` in `ehrmart/contracts.py`) on every encounter emitted by the DuckDB episode mart before downstream analytics, snapshot export, and drift monitoring:
  - `hba1c_pct` (LOINC `4548-4`): `[3.0, 20.0]` %
  - `systolic_bp_mmhg` (LOINC `8480-6`): `[60.0, 260.0]` mmHg
  - `diastolic_bp_mmhg` (LOINC `8462-4`): `[35.0, 160.0]` mmHg
  - Cross-field invariant: `systolic_bp_mmhg > diastolic_bp_mmhg`
  - `time_in_hospital >= 1` day
  - `total_claim_cost >= 0.0` USD
  - Non-finite values (`NaN`, `Inf`) disallowed (`allow_inf_nan=False`).
- **Consequences:** Out-of-range instrument errors are deterministically quarantined (with per-field violation counts and exported to `data/export/quarantined_encounters.csv` when non-empty) instead of corrupting cohort averages or care-coordinator triage rankings.

---

## ADR-003: Quarter-over-Quarter Care-Gap PSI Drift Governance & Scheduled CI

- **Status:** Accepted
- **Context:** Clinical populations, payer mix, and EHR coding completeness shift over time. Without quantitative drift monitoring, care-coordinator capacity projections can silently miscalibrate.
- **Decision:** Implement **Population Stability Index (PSI)** monitoring (`compute_care_gap_psi_monitor` in `ehrmart/contracts.py`) comparing `Recent Q4` against `Baseline Q1–Q3` across three clinical governance dimensions:
  1. `Uncontrolled HbA1c` (`>= 9.0%`)
  2. `Uncontrolled BP` (`>= 140/90 mmHg`)
  3. `Payer Mix` (6-payer distribution)
  - Standard governance thresholds: `< 0.10` (**Stable**), `0.10 – 0.25` (**Moderate Shift**), `>= 0.25` (**Significant Drift**).
- **Operational Governance:** Enforce weekly scheduled GitHub Actions verification (`cron: '0 6 * * 1'`) alongside `ruff check .`, `sqlfluff lint sql/prep_synthea_episodes.sql` (`dialect = duckdb`), and `pytest -v --cov=ehrmart --cov-report=term-missing`.
