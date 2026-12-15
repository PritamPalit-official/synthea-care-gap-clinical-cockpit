"""Pydantic v2 LOINC clinical data contracts and Quarter-over-Quarter Care-Gap PSI drift monitor."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Sequence, Tuple

import numpy as np
import pandas as pd
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, model_validator

LOINC_CLINICAL_BOUNDS: Dict[str, Dict[str, Any]] = {
    "hba1c_pct": {
        "loinc_code": "4548-4",
        "label": "Hemoglobin A1c",
        "min": 3.0,
        "max": 20.0,
        "units": "%",
    },
    "systolic_bp_mmhg": {
        "loinc_code": "8480-6",
        "label": "Systolic Blood Pressure",
        "min": 60.0,
        "max": 260.0,
        "units": "mm[Hg]",
    },
    "diastolic_bp_mmhg": {
        "loinc_code": "8462-4",
        "label": "Diastolic Blood Pressure",
        "min": 35.0,
        "max": 160.0,
        "units": "mm[Hg]",
    },
    "time_in_hospital": {
        "loinc_code": "N/A",
        "label": "Time in Hospital",
        "min": 1,
        "max": None,
        "units": "days",
    },
    "total_claim_cost": {
        "loinc_code": "N/A",
        "label": "Total Claim Cost",
        "min": 0.0,
        "max": None,
        "units": "USD",
    },
}

PSI_STABLE_THRESHOLD = 0.10
PSI_DRIFT_THRESHOLD = 0.25


class EncounterRecord(BaseModel):
    """Strict Pydantic v2 clinical contract for validating incoming Synthea encounter records."""

    model_config = ConfigDict(
        populate_by_name=True,
        allow_inf_nan=False,
        extra="ignore",
    )

    encounter_id: str = Field(..., min_length=1)
    patient_id: str = Field(..., min_length=1)
    payer_name: str = Field(default="Self-Pay", min_length=1)
    encounter_date: date | str | None = None
    hba1c_pct: float | None = Field(
        default=None,
        ge=3.0,
        le=20.0,
        validation_alias=AliasChoices("hba1c_pct", "HbA1c", "hba1c"),
    )
    systolic_bp_mmhg: float | None = Field(
        default=None,
        ge=60.0,
        le=260.0,
        validation_alias=AliasChoices("systolic_bp_mmhg", "SBP", "sbp"),
    )
    diastolic_bp_mmhg: float | None = Field(
        default=None,
        ge=35.0,
        le=160.0,
        validation_alias=AliasChoices("diastolic_bp_mmhg", "DBP", "dbp"),
    )
    time_in_hospital: int = Field(default=1, ge=1)
    total_claim_cost: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def validate_blood_pressure_order(self) -> EncounterRecord:
        """Ensure systolic blood pressure strictly exceeds diastolic blood pressure when both exist."""
        if (
            self.systolic_bp_mmhg is not None
            and self.diastolic_bp_mmhg is not None
            and self.systolic_bp_mmhg <= self.diastolic_bp_mmhg
        ):
            raise ValueError(
                f"systolic_bp_mmhg ({self.systolic_bp_mmhg}) must exceed "
                f"diastolic_bp_mmhg ({self.diastolic_bp_mmhg})"
            )
        return self


def _clean_optional_float(val: Any) -> float | None:
    if val is None or pd.isna(val):
        return None
    return float(val)


def _clean_int(val: Any, default: int = 1) -> int:
    if val is None or pd.isna(val):
        return default
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, np.integer)):
        return int(val)
    if isinstance(val, (float, np.floating)):
        if float(val).is_integer():
            return int(val)
        return val  # type: ignore[return-value]
    return val  # type: ignore[return-value]


def audit_encounter_contracts(
    episodes_df: pd.DataFrame,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """Audit incoming encounters with ``EncounterRecord`` and quarantine out-of-range instrument errors."""
    if episodes_df.empty:
        summary = {
            "total_audited": 0,
            "valid_records": 0,
            "quarantined_records": 0,
            "pass_rate_pct": 100.0,
            "quarantine_rate_pct": 0.0,
            "violations_by_field": {},
            "contract_bounds": LOINC_CLINICAL_BOUNDS,
        }
        return episodes_df.copy(), episodes_df.iloc[0:0].copy(), summary

    valid_indices: list[int] = []
    quarantine_indices: list[int] = []
    quarantine_reasons: list[str] = []
    violations_by_field: Dict[str, int] = {}

    cols = set(episodes_df.columns)
    has_time = "time_in_hospital" in cols
    has_date = "encounter_date" in cols

    records = episodes_df.to_dict(orient="records")
    for idx, row in enumerate(records):
        payload: Dict[str, Any] = {
            "encounter_id": row.get("encounter_id"),
            "patient_id": row.get("patient_id"),
            "payer_name": row.get("payer_name", "Self-Pay"),
            "hba1c_pct": _clean_optional_float(row.get("hba1c_pct")),
            "systolic_bp_mmhg": _clean_optional_float(row.get("systolic_bp_mmhg")),
            "diastolic_bp_mmhg": _clean_optional_float(row.get("diastolic_bp_mmhg")),
            "time_in_hospital": _clean_int(row.get("time_in_hospital"), default=1) if has_time else 1,
            "total_claim_cost": _clean_optional_float(row.get("total_claim_cost")),
        }
        if has_date and row.get("encounter_date") is not None and not pd.isna(row.get("encounter_date")):
            enc_dt = row.get("encounter_date")
            payload["encounter_date"] = enc_dt.date() if hasattr(enc_dt, "date") else str(enc_dt)[:10]

        try:
            EncounterRecord.model_validate(payload)
            valid_indices.append(idx)
        except ValidationError as exc:
            quarantine_indices.append(idx)
            err_parts = []
            for err in exc.errors():
                loc = ".".join(str(x) for x in err.get("loc", ())) or "blood_pressure_order"
                violations_by_field[loc] = violations_by_field.get(loc, 0) + 1
                err_parts.append(f"{loc}: {err.get('msg', 'validation failed')}")
            quarantine_reasons.append("; ".join(err_parts))

    valid_df = episodes_df.iloc[valid_indices].reset_index(drop=True)
    quarantine_df = episodes_df.iloc[quarantine_indices].copy().reset_index(drop=True)
    if not quarantine_df.empty:
        quarantine_df["quarantine_reason"] = quarantine_reasons

    total_audited = len(episodes_df)
    valid_count = len(valid_df)
    quarantine_count = len(quarantine_df)
    pass_rate = round((valid_count / total_audited) * 100.0, 4) if total_audited else 100.0
    quarantine_rate = round((quarantine_count / total_audited) * 100.0, 4) if total_audited else 0.0

    summary = {
        "total_audited": int(total_audited),
        "valid_records": int(valid_count),
        "quarantined_records": int(quarantine_count),
        "pass_rate_pct": pass_rate,
        "quarantine_rate_pct": quarantine_rate,
        "violations_by_field": dict(sorted(violations_by_field.items())),
        "contract_bounds": LOINC_CLINICAL_BOUNDS,
    }
    return valid_df, quarantine_df, summary


def compute_psi(
    baseline_counts: Sequence[float] | np.ndarray,
    recent_counts: Sequence[float] | np.ndarray,
    eps: float = 1e-6,
) -> float:
    """Compute Population Stability Index (PSI) between baseline and recent category counts/weights."""
    base = np.asarray(baseline_counts, dtype=float)
    rec = np.asarray(recent_counts, dtype=float)
    if base.shape != rec.shape:
        raise ValueError("baseline_counts and recent_counts must have identical shape")
    if base.size == 0:
        return 0.0
    if np.any(base < 0) or np.any(rec < 0):
        raise ValueError("Counts/weights must be non-negative")

    base_sum = float(base.sum())
    rec_sum = float(rec.sum())
    if base_sum == 0.0 or rec_sum == 0.0:
        return 0.0

    p_base = base / base_sum
    p_rec = rec / rec_sum

    if np.allclose(p_base, p_rec, atol=1e-12):
        return 0.0

    p_base_smooth = np.where(p_base <= 0.0, eps, p_base)
    p_rec_smooth = np.where(p_rec <= 0.0, eps, p_rec)
    p_base_smooth = p_base_smooth / p_base_smooth.sum()
    p_rec_smooth = p_rec_smooth / p_rec_smooth.sum()

    psi_val = float(np.sum((p_rec_smooth - p_base_smooth) * np.log(p_rec_smooth / p_base_smooth)))
    return round(max(0.0, psi_val), 6)


def classify_psi_status(psi_value: float) -> str:
    """Classify PSI value into clinical governance drift tiers."""
    if psi_value < PSI_STABLE_THRESHOLD:
        return "Stable"
    if psi_value < PSI_DRIFT_THRESHOLD:
        return "Moderate Shift"
    return "Significant Drift"


def _binary_flag_counts(series: pd.Series) -> np.ndarray:
    s = series.fillna(0).astype(int)
    pos = int((s == 1).sum())
    neg = int((s == 0).sum())
    return np.array([neg, pos], dtype=float)


def compute_care_gap_psi_monitor(episodes_df: pd.DataFrame) -> Dict[str, Any]:
    """Compute Quarter-over-Quarter Care-Gap PSI for Uncontrolled HbA1c, Uncontrolled BP, and payer mix.

    Compares ``Recent Q4`` against ``Baseline Q1-Q3`` across the latest four clinical quarters,
    and returns full quarter-by-quarter PSI drift trajectory across all available quarters.
    """
    df = episodes_df.copy()
    dt = pd.to_datetime(df["encounter_date"], errors="coerce")
    df["quarter"] = dt.dt.to_period("Q").astype(str)
    df = df[df["quarter"] != "NaT"].copy()

    quarters = sorted(df["quarter"].unique().tolist())
    if len(quarters) >= 4:
        window_quarters = quarters[-4:]
        baseline_quarters = window_quarters[:3]
        recent_quarter = window_quarters[3]
    elif len(quarters) >= 2:
        baseline_quarters = quarters[:-1]
        recent_quarter = quarters[-1]
    else:
        baseline_quarters = quarters
        recent_quarter = quarters[0] if quarters else "N/A"

    baseline_df = df[df["quarter"].isin(baseline_quarters)]
    recent_df = df[df["quarter"] == recent_quarter]

    all_payers = sorted(df["payer_name"].dropna().unique().tolist())

    # 1. Uncontrolled HbA1c PSI
    base_hba1c_counts = _binary_flag_counts(baseline_df["uncontrolled_hba1c_flag"])
    rec_hba1c_counts = _binary_flag_counts(recent_df["uncontrolled_hba1c_flag"])
    psi_hba1c = compute_psi(base_hba1c_counts, rec_hba1c_counts)
    base_hba1c_pct = round(float(baseline_df["uncontrolled_hba1c_flag"].mean()) * 100.0, 2)
    rec_hba1c_pct = round(float(recent_df["uncontrolled_hba1c_flag"].mean()) * 100.0, 2)

    # 2. Uncontrolled BP PSI
    base_bp_counts = _binary_flag_counts(baseline_df["uncontrolled_bp_flag"])
    rec_bp_counts = _binary_flag_counts(recent_df["uncontrolled_bp_flag"])
    psi_bp = compute_psi(base_bp_counts, rec_bp_counts)
    base_bp_pct = round(float(baseline_df["uncontrolled_bp_flag"].mean()) * 100.0, 2)
    rec_bp_pct = round(float(recent_df["uncontrolled_bp_flag"].mean()) * 100.0, 2)

    # 3. Payer mix PSI
    base_payer_vc = baseline_df["payer_name"].value_counts()
    rec_payer_vc = recent_df["payer_name"].value_counts()
    base_payer_counts = np.array([float(base_payer_vc.get(p, 0)) for p in all_payers], dtype=float)
    rec_payer_counts = np.array([float(rec_payer_vc.get(p, 0)) for p in all_payers], dtype=float)
    psi_payer = compute_psi(base_payer_counts, rec_payer_counts)

    payer_mix_comparison = []
    base_total = float(base_payer_counts.sum()) or 1.0
    rec_total = float(rec_payer_counts.sum()) or 1.0
    for idx, payer in enumerate(all_payers):
        b_share = round((base_payer_counts[idx] / base_total) * 100.0, 2)
        r_share = round((rec_payer_counts[idx] / rec_total) * 100.0, 2)
        payer_mix_comparison.append(
            {
                "payer_name": payer,
                "baseline_q1_q3_pct": b_share,
                "recent_q4_pct": r_share,
                "delta_pp": round(r_share - b_share, 2),
            }
        )

    # Quarter-by-quarter PSI trajectory against Baseline Q1-Q3
    quarterly_trajectory = []
    for q in quarters:
        q_df = df[df["quarter"] == q]
        q_hba1c_psi = compute_psi(base_hba1c_counts, _binary_flag_counts(q_df["uncontrolled_hba1c_flag"]))
        q_bp_psi = compute_psi(base_bp_counts, _binary_flag_counts(q_df["uncontrolled_bp_flag"]))
        q_vc = q_df["payer_name"].value_counts()
        q_payer_counts = np.array([float(q_vc.get(p, 0)) for p in all_payers], dtype=float)
        q_payer_psi = compute_psi(base_payer_counts, q_payer_counts)
        q_max_psi = round(max(q_hba1c_psi, q_bp_psi, q_payer_psi), 6)
        quarterly_trajectory.append(
            {
                "quarter": q,
                "encounters": int(len(q_df)),
                "uncontrolled_hba1c_pct": round(float(q_df["uncontrolled_hba1c_flag"].mean()) * 100.0, 2),
                "uncontrolled_bp_pct": round(float(q_df["uncontrolled_bp_flag"].mean()) * 100.0, 2),
                "psi_hba1c": q_hba1c_psi,
                "psi_bp": q_bp_psi,
                "psi_payer_mix": q_payer_psi,
                "max_psi": q_max_psi,
                "drift_status": classify_psi_status(q_max_psi),
                "window_role": (
                    "Recent Q4"
                    if q == recent_quarter
                    else ("Baseline Q1-Q3" if q in baseline_quarters else "Prior Historical")
                ),
            }
        )

    max_recent_psi = round(max(psi_hba1c, psi_bp, psi_payer), 6)

    return {
        "baseline_quarters": baseline_quarters,
        "recent_quarter": recent_quarter,
        "comparison_label": f"{recent_quarter} vs {'/'.join(baseline_quarters)}",
        "baseline_encounters": int(len(baseline_df)),
        "recent_encounters": int(len(recent_df)),
        "thresholds": {
            "stable_lt": PSI_STABLE_THRESHOLD,
            "moderate_lt": PSI_DRIFT_THRESHOLD,
            "significant_ge": PSI_DRIFT_THRESHOLD,
        },
        "max_psi": max_recent_psi,
        "overall_status": classify_psi_status(max_recent_psi),
        "dimensions": {
            "uncontrolled_hba1c": {
                "psi": psi_hba1c,
                "status": classify_psi_status(psi_hba1c),
                "baseline_rate_pct": base_hba1c_pct,
                "recent_rate_pct": rec_hba1c_pct,
                "delta_pp": round(rec_hba1c_pct - base_hba1c_pct, 2),
            },
            "uncontrolled_bp": {
                "psi": psi_bp,
                "status": classify_psi_status(psi_bp),
                "baseline_rate_pct": base_bp_pct,
                "recent_rate_pct": rec_bp_pct,
                "delta_pp": round(rec_bp_pct - base_bp_pct, 2),
            },
            "payer_mix": {
                "psi": psi_payer,
                "status": classify_psi_status(psi_payer),
                "categories_count": len(all_payers),
            },
        },
        "payer_mix_comparison": payer_mix_comparison,
        "quarterly_trajectory": quarterly_trajectory,
    }
