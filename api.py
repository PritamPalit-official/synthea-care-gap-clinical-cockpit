"""FastAPI Clinical Care-Gap Microservice with structured JSON logging and telemetry."""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import pandas as pd
from fastapi import FastAPI, Query, Request
from pydantic import BaseModel, Field

from ehrmart.analytics import simulate_care_coordinator_capacity
from ehrmart.contracts import LOINC_CLINICAL_BOUNDS
from ehrmart.pipeline import run_pipeline

ROOT = Path(__file__).resolve().parent
SNAPSHOT_PATH = ROOT / "assets" / "readout_snapshot.json"
PATIENT_CSV = ROOT / "data" / "export" / "patient_cohort_summary.csv"
LOD_CSV = ROOT / "data" / "export" / "payer_condition_lod_benchmarks.csv"


class JsonLogFormatter(logging.Formatter):
    """Format log records as single-line structured JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("request_id", "method", "path", "status_code", "duration_ms"):
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val
        return json.dumps(payload)


def _configure_json_logger() -> logging.Logger:
    log = logging.getLogger("ehrmart.api")
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    return log


logger = _configure_json_logger()

_START_TIME = time.monotonic()
_TELEMETRY: Dict[str, Any] = {
    "requests_total": 0,
    "errors_total": 0,
    "total_latency_ms": 0.0,
    "requests_by_endpoint": {},
}


@lru_cache(maxsize=1)
def get_cockpit_state() -> Dict[str, Any]:
    """Load verified snapshot and cohort CSVs, bootstrapping pipeline if missing."""
    if not (SNAPSHOT_PATH.exists() and PATIENT_CSV.exists() and LOD_CSV.exists()):
        run_pipeline(ROOT)
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    patient_df = pd.read_csv(PATIENT_CSV)
    lod_df = pd.read_csv(LOD_CSV)
    return {
        "snapshot": snapshot,
        "patient_df": patient_df,
        "lod_df": lod_df,
    }


class OutreachSimulationRequest(BaseModel):
    """Input parameters for the Care-Coordinator Outreach ROI Simulator."""

    outreach_calls_per_nurse_day: int = Field(default=18, ge=1, le=60)
    target_min_decile: int = Field(default=9, ge=1, le=10)
    nurse_fte: int = Field(default=4, ge=1, le=50)
    working_days_per_year: int = Field(default=250, ge=1, le=365)
    calls_per_engaged_patient: float = Field(default=10.0, gt=0.0, le=50.0)
    er_reduction_effectiveness: float = Field(default=0.28, gt=0.0, le=1.0)


app = FastAPI(
    title="Synthea Care-Gap Clinical Cockpit API",
    description=(
        "Production clinical analytics microservice serving Nested LOD care-gap benchmarks, "
        "Care-Coordinator outreach ROI simulations, and LOINC contract & PSI telemetry."
    ),
    version="2.0.0",
)


@app.middleware("http")
async def telemetry_and_json_logging_middleware(request: Request, call_next: Any) -> Any:
    request_id = uuid.uuid4().hex[:12]
    t0 = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception:
        _TELEMETRY["errors_total"] += 1
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        logger.error(
            "Unhandled API exception",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": status_code,
                "duration_ms": duration_ms,
            },
        )
        raise

    duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    _TELEMETRY["requests_total"] += 1
    _TELEMETRY["total_latency_ms"] += duration_ms
    if status_code >= 400:
        _TELEMETRY["errors_total"] += 1
    endpoint_key = f"{request.method} {request.url.path}"
    _TELEMETRY["requests_by_endpoint"][endpoint_key] = (
        _TELEMETRY["requests_by_endpoint"].get(endpoint_key, 0) + 1
    )

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-Ms"] = str(duration_ms)
    logger.info(
        "HTTP request completed",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": status_code,
            "duration_ms": duration_ms,
        },
    )
    return response


@app.get("/health")
def health() -> Dict[str, Any]:
    """Readiness & liveness check verifying clinical warehouse snapshot availability."""
    state = get_cockpit_state()
    cs = state["snapshot"]["cohort_summary"]
    return {
        "status": "healthy",
        "service": "synthea-care-gap-clinical-cockpit",
        "version": "2.0.0",
        "source_mode": state["snapshot"]["source_mode"],
        "unique_patients": cs["unique_patients"],
        "total_encounters": cs["total_encounters"],
    }


@app.get("/metrics")
def metrics() -> Dict[str, Any]:
    """Service telemetry and clinical governance gauges."""
    state = get_cockpit_state()
    snap = state["snapshot"]
    cs = snap["cohort_summary"]
    audit = snap.get("data_contract_audit", {})
    psi = snap.get("care_gap_psi_monitor", {})
    req_total = _TELEMETRY["requests_total"]
    avg_latency = round(_TELEMETRY["total_latency_ms"] / req_total, 3) if req_total > 0 else 0.0

    return {
        "uptime_seconds": round(time.monotonic() - _START_TIME, 2),
        "requests_total": req_total,
        "errors_total": _TELEMETRY["errors_total"],
        "avg_latency_ms": avg_latency,
        "requests_by_endpoint": dict(_TELEMETRY["requests_by_endpoint"]),
        "clinical_gauges": {
            "unique_patients": cs["unique_patients"],
            "total_encounters": cs["total_encounters"],
            "nested_lod_hba1c_pct": cs["patient_nested_uncontrolled_hba1c_pct"],
            "naive_encounter_hba1c_pct": cs["naive_encounter_uncontrolled_hba1c_pct"],
            "hba1c_naive_distortion_pp": cs["overall_hba1c_naive_distortion_pp"],
            "contract_pass_rate_pct": audit.get("pass_rate_pct", 100.0),
            "quarantined_records": audit.get("quarantined_records", 0),
            "care_gap_max_psi": psi.get("max_psi", 0.0),
            "care_gap_psi_status": psi.get("overall_status", "Stable"),
        },
    }


@app.get("/cohort/care-gap")
def get_cohort_care_gap(
    payer_name: str | None = Query(default=None, description="Optional payer filter (e.g. Medicaid)"),
    condition_code: str | None = Query(default=None, description="Optional SNOMED condition code"),
) -> Dict[str, Any]:
    """Return cohort care-gap summary and Nested LOD vs. Naive Encounter distortion benchmarks."""
    state = get_cockpit_state()
    snap = state["snapshot"]
    lod_df = state["lod_df"].copy()

    if payer_name:
        lod_df = lod_df[lod_df["payer_name"].str.lower() == payer_name.strip().lower()]
    if condition_code:
        lod_df = lod_df[lod_df["condition_code"].astype(str) == condition_code.strip()]

    return {
        "source_mode": snap["source_mode"],
        "cohort_summary": snap["cohort_summary"],
        "highest_lod_distortion_slice": snap["highest_lod_distortion_slice"],
        "payer_benchmarks": snap["payer_benchmarks"],
        "filters": {"payer_name": payer_name, "condition_code": condition_code},
        "matched_slices": int(len(lod_df)),
        "payer_condition_lod_benchmarks": lod_df.to_dict(orient="records"),
    }


@app.post("/simulate/outreach-roi")
def simulate_outreach_roi(payload: OutreachSimulationRequest) -> Dict[str, Any]:
    """Run the Care-Coordinator Outreach Capacity & Payer ROI Simulator."""
    state = get_cockpit_state()
    result = simulate_care_coordinator_capacity(
        patient_df=state["patient_df"],
        outreach_calls_per_nurse_day=payload.outreach_calls_per_nurse_day,
        target_min_decile=payload.target_min_decile,
        nurse_fte=payload.nurse_fte,
        working_days_per_year=payload.working_days_per_year,
        calls_per_engaged_patient=payload.calls_per_engaged_patient,
        er_reduction_effectiveness=payload.er_reduction_effectiveness,
    )
    result["roi_per_fte_usd"] = round(
        result["projected_payer_cost_savings_usd"] / payload.nurse_fte, 2
    )
    return result


@app.get("/monitoring/contracts")
def monitoring_contracts() -> Dict[str, Any]:
    """Return Pydantic v2 LOINC contract audit summary and Care-Gap QoQ PSI drift monitor."""
    state = get_cockpit_state()
    snap = state["snapshot"]
    return {
        "source_mode": snap["source_mode"],
        "loinc_clinical_bounds": LOINC_CLINICAL_BOUNDS,
        "data_contract_audit": snap.get("data_contract_audit", {}),
        "care_gap_psi_monitor": snap.get("care_gap_psi_monitor", {}),
    }
