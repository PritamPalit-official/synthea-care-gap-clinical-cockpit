"""Real MITRE Synthea CSV bundle loader, LOINC mapper, and EncounterRecord validation pipeline."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, Mapping

import duckdb
import pandas as pd

from ehrmart.analytics import build_readout_snapshot, compute_nested_lod_benchmarks
from ehrmart.contracts import audit_encounter_contracts, compute_care_gap_psi_monitor
from ehrmart.generator import register_synthea_tables

REQUIRED_SYNTHEA_TABLES = ("patients", "encounters", "observations", "conditions")
OPTIONAL_SYNTHEA_TABLES = ("payers", "medications", "procedures", "immunizations")

LOINC_OBSERVATION_MAP: Dict[str, Dict[str, str]] = {
    "4548-4": {"field": "hba1c_pct", "label": "Hemoglobin A1c", "units": "%"},
    "8480-6": {"field": "systolic_bp_mmhg", "label": "Systolic Blood Pressure", "units": "mm[Hg]"},
    "8462-4": {"field": "diastolic_bp_mmhg", "label": "Diastolic Blood Pressure", "units": "mm[Hg]"},
    "39156-5": {"field": "bmi_kg_m2", "label": "Body Mass Index (BMI)", "units": "kg/m2"},
}

REQUIRED_COLUMNS: Dict[str, set[str]] = {
    "patients": {"id", "birthdate", "gender"},
    "encounters": {"id", "start", "patient", "encounterclass"},
    "observations": {"encounter", "code", "value"},
    "conditions": {"patient", "code", "description"},
}

_STRING_COLUMNS = (
    "id",
    "patient",
    "encounter",
    "payer",
    "code",
    "reasoncode",
    "value",
    "name",
    "description",
    "reasondescription",
    "birthdate",
    "start",
    "stop",
    "gender",
    "race",
    "ethnicity",
    "city",
    "encounterclass",
)


def _read_csv_source(source: Any) -> pd.DataFrame:
    if isinstance(source, pd.DataFrame):
        df = source.copy()
    elif isinstance(source, (str, Path)):
        df = pd.read_csv(source, low_memory=False)
    elif isinstance(source, (bytes, bytearray)):
        df = pd.read_csv(io.BytesIO(source), low_memory=False)
    else:
        if hasattr(source, "seek"):
            source.seek(0)
        df = pd.read_csv(source, low_memory=False)
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df


def _ensure_columns(df: pd.DataFrame, defaults: Dict[str, Any]) -> pd.DataFrame:
    out = df.copy()
    for col, default_val in defaults.items():
        if col not in out.columns:
            out[col] = default_val
    for col in _STRING_COLUMNS:
        if col in out.columns:
            out[col] = out[col].where(out[col].notna(), None)
            out[col] = out[col].map(lambda v: None if v is None else str(v))
    return out


def _build_fallback_payers(encounters_df: pd.DataFrame) -> pd.DataFrame:
    payer_ids = (
        encounters_df["payer"].dropna().astype(str).unique().tolist()
        if "payer" in encounters_df.columns
        else []
    )
    if not payer_ids:
        return pd.DataFrame({"id": ["SELF-PAY"], "name": ["Self-Pay"]})
    rows = []
    self_pay_ids = {"", "nan", "none", "self-pay", "00000000-0000-0000-0000-000000000000"}
    for idx, pid in enumerate(sorted(payer_ids), start=1):
        label = "Self-Pay" if pid.lower() in self_pay_ids else f"Synthea Payer {idx}"
        rows.append({"id": pid, "name": label})
    return pd.DataFrame(rows)


def _normalize_synthea_tables(tables: Dict[str, pd.DataFrame]) -> Dict[str, pd.DataFrame]:
    for req in REQUIRED_SYNTHEA_TABLES:
        if req not in tables:
            raise ValueError(f"Missing required MITRE Synthea table: '{req}.csv'")
        missing_cols = sorted(REQUIRED_COLUMNS[req] - set(tables[req].columns))
        if missing_cols:
            raise ValueError(f"Table '{req}.csv' is missing required columns: {missing_cols}")

    patients = _ensure_columns(
        tables["patients"],
        {"race": "unknown", "ethnicity": "unknown", "city": "Unknown"},
    )
    encounters = _ensure_columns(
        tables["encounters"],
        {
            "stop": tables["encounters"]["start"],
            "payer": "SELF-PAY",
            "base_encounter_cost": 0.0,
            "total_claim_cost": 0.0,
            "payer_coverage": 0.0,
            "reasoncode": None,
            "reasondescription": None,
        },
    )
    observations = _ensure_columns(
        tables["observations"],
        {"date": None, "patient": None, "category": "laboratory", "description": "", "units": ""},
    )
    conditions = _ensure_columns(
        tables["conditions"],
        {"start": "2024-01-01", "stop": None, "encounter": None},
    )

    payers = (
        _ensure_columns(tables["payers"], {"id": "SELF-PAY", "name": "Self-Pay"})
        if "payers" in tables and not tables["payers"].empty
        else _build_fallback_payers(encounters)
    )
    medications = (
        _ensure_columns(tables["medications"], {"patient": None, "dispenses": 0, "stop": None})
        if "medications" in tables
        else pd.DataFrame(
            {
                "patient": pd.Series(dtype="object"),
                "dispenses": pd.Series(dtype="float64"),
                "stop": pd.Series(dtype="object"),
            }
        )
    )
    procedures = (
        _ensure_columns(tables["procedures"], {"patient": None})
        if "procedures" in tables
        else pd.DataFrame({"patient": pd.Series(dtype="object")})
    )
    immunizations = (
        _ensure_columns(tables["immunizations"], {"patient": None})
        if "immunizations" in tables
        else pd.DataFrame({"patient": pd.Series(dtype="object")})
    )

    return {
        "patients": patients,
        "payers": payers,
        "encounters": encounters,
        "conditions": conditions,
        "observations": observations,
        "medications": medications,
        "procedures": procedures,
        "immunizations": immunizations,
    }


def map_loinc_observations(observations_df: pd.DataFrame) -> Dict[str, Any]:
    """Extract and summarize LOINC clinical observations (4548-4, 8480-6, 8462-4, 39156-5)."""
    df = observations_df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    df["code"] = df["code"].astype(str).str.strip()
    df["numeric_value"] = pd.to_numeric(df["value"], errors="coerce")

    counts_by_loinc: Dict[str, int] = {}
    for loinc_code, meta in LOINC_OBSERVATION_MAP.items():
        matched = df[(df["code"] == loinc_code) & df["numeric_value"].notna()]
        counts_by_loinc[loinc_code] = int(len(matched))
        counts_by_loinc[meta["field"]] = int(len(matched))

    relevant = df[df["code"].isin(LOINC_OBSERVATION_MAP) & df["numeric_value"].notna()].copy()
    if relevant.empty:
        pivoted = pd.DataFrame(
            columns=["encounter_id", "hba1c_pct", "systolic_bp_mmhg", "diastolic_bp_mmhg", "bmi_kg_m2"]
        )
    else:
        relevant["field"] = relevant["code"].map(lambda c: LOINC_OBSERVATION_MAP[c]["field"])
        pivoted = (
            relevant.pivot_table(
                index="encounter",
                columns="field",
                values="numeric_value",
                aggfunc="max",
            )
            .reset_index()
            .rename(columns={"encounter": "encounter_id"})
        )
        pivoted.columns.name = None
        for meta in LOINC_OBSERVATION_MAP.values():
            if meta["field"] not in pivoted.columns:
                pivoted[meta["field"]] = pd.NA

    return {
        "total_observations": int(len(df)),
        "mapped_loinc_observations": int(len(relevant)),
        "counts_by_loinc": counts_by_loinc,
        "pivoted_observations": pivoted,
    }


def load_synthea_bundle(sources: Path | str | Mapping[str, Any]) -> Dict[str, pd.DataFrame]:
    """Load and normalize a MITRE Synthea CSV bundle from a folder or mapping of file-like objects."""
    raw_tables: Dict[str, pd.DataFrame] = {}

    if isinstance(sources, (str, Path)):
        bundle_dir = Path(sources)
        for name in REQUIRED_SYNTHEA_TABLES + OPTIONAL_SYNTHEA_TABLES:
            csv_path = bundle_dir / f"{name}.csv"
            if csv_path.exists():
                raw_tables[name] = _read_csv_source(csv_path)
    else:
        for key, src in sources.items():
            if src is None:
                continue
            norm_key = str(key).strip().lower().removesuffix(".csv")
            if norm_key in REQUIRED_SYNTHEA_TABLES or norm_key in OPTIONAL_SYNTHEA_TABLES:
                raw_tables[norm_key] = _read_csv_source(src)

    return _normalize_synthea_tables(raw_tables)


def run_synthea_bundle_pipeline(
    sources: Path | str | Mapping[str, Any],
    sql_path: Path | None = None,
    source_mode: str = "mitre_synthea_bundle_upload",
) -> Dict[str, Any]:
    """Ingest a MITRE Synthea CSV bundle, run DuckDB SQL mart, validate LOINC contracts, and build snapshot."""
    tables = load_synthea_bundle(sources)
    loinc_summary = map_loinc_observations(tables["observations"])

    resolved_sql = sql_path or (Path(__file__).resolve().parent.parent / "sql" / "prep_synthea_episodes.sql")
    sql_script = resolved_sql.read_text(encoding="utf-8")

    con = duckdb.connect(":memory:")
    try:
        register_synthea_tables(con, tables)
        con.execute(sql_script)
        raw_episodes_df = con.execute("SELECT * FROM clinical_episodes").df()
    finally:
        con.close()

    valid_episodes_df, quarantine_df, contract_audit = audit_encounter_contracts(raw_episodes_df)
    if valid_episodes_df.empty:
        raise ValueError("All uploaded encounters failed EncounterRecord Pydantic validation; nothing to analyze.")

    con_valid = duckdb.connect(":memory:")
    try:
        con_valid.register("valid_episodes", valid_episodes_df)
        patient_df = con_valid.execute(
            """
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
            FROM valid_episodes
            GROUP BY patient_id
            """
        ).df()
    finally:
        con_valid.close()

    lod_df = compute_nested_lod_benchmarks(valid_episodes_df)
    psi_monitor = compute_care_gap_psi_monitor(valid_episodes_df)
    snapshot = build_readout_snapshot(
        episodes_df=valid_episodes_df,
        patient_df=patient_df,
        lod_df=lod_df,
        source_mode=source_mode,
        contract_audit=contract_audit,
        psi_monitor=psi_monitor,
    )

    return {
        "source_mode": source_mode,
        "tables": tables,
        "loinc_summary": {
            "total_observations": loinc_summary["total_observations"],
            "mapped_loinc_observations": loinc_summary["mapped_loinc_observations"],
            "counts_by_loinc": loinc_summary["counts_by_loinc"],
        },
        "episodes_df": valid_episodes_df,
        "quarantine_df": quarantine_df,
        "patient_df": patient_df,
        "lod_df": lod_df,
        "contract_audit": contract_audit,
        "psi_monitor": psi_monitor,
        "snapshot": snapshot,
    }
