"""Safe Clinical SQL Copilot & High-Risk Care-Coordinator Outreach Queue."""

from __future__ import annotations

import re
from typing import Any

import duckdb
import httpx
import pandas as pd

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|COPY|EXPORT|IMPORT|PRAGMA|CALL|GRANT|REVOKE)\b",
    re.IGNORECASE,
)

PRESET_CLINICAL_QUESTIONS: dict[str, dict[str, str]] = {
    "Payer x Condition nested LOD gap vs naive encounter inflation": {
        "explanation": (
            "Ranks payer-condition cells by patient-level uncontrolled HbA1c % "
            "alongside naive repeat-visit distortion."
        ),
        "sql": (
            "SELECT\n"
            "  payer_name,\n"
            "  condition_name,\n"
            "  unique_patients,\n"
            "  total_encounters,\n"
            "  nested_lod_hba1c_pct,\n"
            "  naive_encounter_hba1c_pct,\n"
            "  hba1c_naive_distortion_pp,\n"
            "  nested_lod_bp_pct,\n"
            "  total_er_visits\n"
            "FROM payer_lod_benchmarks\n"
            "ORDER BY nested_lod_hba1c_pct DESC\n"
            "LIMIT 20"
        ),
    },
    "Risk decile concentration of preventable ER visits & uncontrolled HbA1c": {
        "explanation": (
            "Aggregates chronic patient counts, uncontrolled HbA1c %, "
            "and ER encounter burden by risk decile."
        ),
        "sql": (
            "SELECT\n"
            "  patient_risk_decile,\n"
            "  COUNT(*) AS patients,\n"
            "  ROUND(100.0 * AVG(patient_uncontrolled_hba1c_flag), 2) AS uncontrolled_hba1c_pct,\n"
            "  ROUND(100.0 * AVG(patient_uncontrolled_bp_flag), 2) AS uncontrolled_bp_pct,\n"
            "  SUM(er_visit_count) AS total_er_visits,\n"
            "  ROUND(AVG(er_visit_count), 2) AS avg_er_visits_per_patient\n"
            "FROM patient_cohort\n"
            "GROUP BY patient_risk_decile\n"
            "ORDER BY patient_risk_decile DESC"
        ),
    },
    "Payer-level uncontrolled BP & care-gap summary": {
        "explanation": "Compares patient-level uncontrolled hypertension, HbA1c gaps, and ER burden across payers.",
        "sql": (
            "SELECT\n"
            "  payer_name,\n"
            "  COUNT(*) AS patients,\n"
            "  ROUND(100.0 * AVG(patient_uncontrolled_bp_flag), 2) AS uncontrolled_bp_pct,\n"
            "  ROUND(100.0 * AVG(patient_uncontrolled_hba1c_flag), 2) AS uncontrolled_hba1c_pct,\n"
            "  SUM(er_visit_count) AS total_er_visits,\n"
            "  ROUND(SUM(total_claim_cost_usd), 2) AS total_claim_cost_usd\n"
            "FROM patient_cohort\n"
            "GROUP BY payer_name\n"
            "ORDER BY total_er_visits DESC"
        ),
    },
    "Highest-risk dual-uncontrolled patients for immediate RN outreach": {
        "explanation": (
            "Lists Decile 9-10 patients who have both uncontrolled HbA1c "
            "and uncontrolled BP, sorted by ER visits."
        ),
        "sql": (
            "SELECT\n"
            "  patient_id,\n"
            "  payer_name,\n"
            "  condition_name,\n"
            "  patient_risk_decile,\n"
            "  er_visit_count,\n"
            "  max_hba1c_pct,\n"
            "  max_sbp_mmhg,\n"
            "  total_claim_cost_usd\n"
            "FROM patient_cohort\n"
            "WHERE patient_risk_decile >= 9\n"
            "  AND patient_uncontrolled_hba1c_flag = 1\n"
            "  AND patient_uncontrolled_bp_flag = 1\n"
            "ORDER BY er_visit_count DESC, max_hba1c_pct DESC\n"
            "LIMIT 25"
        ),
    },
}


def safe_read_secret(key: str) -> Any:
    """Safely inspect Streamlit secrets without crashing when secrets.toml is absent."""
    try:
        import streamlit as st

        return st.secrets.get(key)
    except Exception:
        return None


def validate_readonly_sql(sql: str) -> tuple[bool, str]:
    """Validate that SQL is a single read-only SELECT/WITH statement."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        return False, "SQL query cannot be empty."
    if ";" in cleaned:
        return False, "Only a single read-only SQL statement is permitted."
    if not re.match(r"^(SELECT|WITH)\b", cleaned, flags=re.IGNORECASE):
        return False, "Only read-only SELECT or WITH statements are permitted."
    match = _FORBIDDEN_SQL_RE.search(cleaned)
    if match:
        return False, f"Blocked non-read-only keyword: {match.group(1).upper()}"
    return True, cleaned


def query_clinical_cohort(
    sql: str,
    patient_df: pd.DataFrame,
    lod_df: pd.DataFrame,
    max_rows: int = 500,
) -> tuple[pd.DataFrame, str | None]:
    """Execute read-only SQL over in-memory patient_cohort and payer_lod_benchmarks frames."""
    ok, msg = validate_readonly_sql(sql)
    if not ok:
        return pd.DataFrame(), msg

    con = duckdb.connect(database=":memory:")
    try:
        con.register("patient_cohort", patient_df)
        con.register("payer_lod_benchmarks", lod_df)
        wrapped = f"SELECT * FROM ({msg}) AS _clinical_q LIMIT {int(max_rows)}"  # nosec B608
        return con.execute(wrapped).df(), None
    except Exception as exc:
        return pd.DataFrame(), f"Clinical SQL error: {exc}"
    finally:
        con.close()


def _translate_via_gemini(question: str, api_key: str) -> str | None:
    """Optionally translate clinical questions to read-only DuckDB SQL via Gemini."""
    prompt = (
        "Write ONE valid read-only DuckDB SELECT or WITH query using these registered tables:\n"
        "1. patient_cohort(patient_id, payer_name, condition_name, patient_risk_decile, "
        "er_visit_count, patient_uncontrolled_hba1c_flag, patient_uncontrolled_bp_flag, "
        "max_hba1c_pct, max_sbp_mmhg, total_claim_cost_usd)\n"
        "2. payer_lod_benchmarks(payer_name, condition_name, unique_patients, total_encounters, "
        "nested_lod_hba1c_pct, naive_encounter_hba1c_pct, hba1c_naive_distortion_pp, "
        "nested_lod_bp_pct, total_er_visits)\n"
        "Return raw SQL only.\n"
        f"Question: {question}"
    )
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    try:
        resp = httpx.post(
            url,
            params={"key": api_key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=10.0,
        )
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        text = re.sub(r"^```(?:sql)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
        ok, cleaned = validate_readonly_sql(text)
        return cleaned if ok else None
    except Exception:
        return None


def resolve_clinical_question(question: str, api_key: str | None = None) -> dict[str, str]:
    """Resolve clinical prompt into validated DuckDB SQL over patient/LOD tables."""
    q_clean = question.strip()
    if q_clean in PRESET_CLINICAL_QUESTIONS:
        item = PRESET_CLINICAL_QUESTIONS[q_clean]
        return {"mode": "Preset Template", "sql": item["sql"], "explanation": item["explanation"]}

    if api_key:
        llm_sql = _translate_via_gemini(q_clean, api_key)
        if llm_sql:
            return {
                "mode": "Gemini Clinical NL-to-SQL",
                "sql": llm_sql,
                "explanation": f"Generated clinical query for: {q_clean}",
            }

    lower = q_clean.lower()
    if any(k in lower for k in ("decile", "risk", "burden", "concentration")):
        key = "Risk decile concentration of preventable ER visits & uncontrolled HbA1c"
    elif any(k in lower for k in ("bp", "hypertension", "blood pressure")):
        key = "Payer-level uncontrolled BP & care-gap summary"
    elif any(k in lower for k in ("outreach", "patient", "dual", "high-risk", "highest")):
        key = "Highest-risk dual-uncontrolled patients for immediate RN outreach"
    else:
        key = "Payer x Condition nested LOD gap vs naive encounter inflation"

    item = PRESET_CLINICAL_QUESTIONS[key]
    return {
        "mode": "Deterministic Clinical Router",
        "sql": item["sql"],
        "explanation": f"Matched '{key}' — {item['explanation']}",
    }


def build_outreach_queue(
    patient_df: pd.DataFrame,
    min_decile: int = 9,
    limit: int = 100,
) -> pd.DataFrame:
    """Build prioritized RN outreach worklist for interactive st.data_editor triage."""
    sub = patient_df[patient_df["patient_risk_decile"] >= min_decile].copy()
    if sub.empty:
        sub = patient_df.copy()

    sort_cols = [c for c in ["patient_risk_decile", "er_visit_count"] if c in sub.columns]
    if sort_cols:
        sub = sub.sort_values(sort_cols, ascending=[False] * len(sort_cols))

    keep_cols = [
        c
        for c in [
            "patient_id",
            "payer_name",
            "condition_name",
            "patient_risk_decile",
            "er_visit_count",
            "patient_uncontrolled_hba1c_flag",
            "patient_uncontrolled_bp_flag",
            "max_hba1c_pct",
            "max_sbp_mmhg",
        ]
        if c in sub.columns
    ]
    queue = sub[keep_cols].head(limit).copy().reset_index(drop=True)
    queue["Outreach_Status"] = "Pending"
    queue["Assigned_RN"] = "Care_Team_A"
    queue["Call_Notes"] = ""
    return queue
