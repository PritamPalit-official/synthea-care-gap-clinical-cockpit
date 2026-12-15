"""Scale & throughput benchmark for Synthea EHR generation, DuckDB SQL, and LOINC contracts."""

from __future__ import annotations

import argparse
import json
import time
import tracemalloc
from pathlib import Path
from typing import Any, Dict, Sequence

import duckdb

from ehrmart.contracts import audit_encounter_contracts, compute_care_gap_psi_monitor
from ehrmart.generator import generate_synthea_tables, register_synthea_tables


def run_scale_benchmark(
    encounter_sizes: Sequence[int] = (10000, 60000, 150000),
    sql_path: Path | None = None,
    output_path: Path | None = None,
) -> Dict[str, Any]:
    """Measure latency, throughput, and peak memory across Synthea cohort scales."""
    root = Path(__file__).resolve().parent.parent
    resolved_sql = sql_path or (root / "sql" / "prep_synthea_episodes.sql")
    sql_script = resolved_sql.read_text(encoding="utf-8")

    results = []
    for n_encounters in encounter_sizes:
        n_patients = max(500, round(n_encounters * (6500 / 60000)))
        tracemalloc.start()
        t_start = time.perf_counter()

        t0 = time.perf_counter()
        tables = generate_synthea_tables(n_patients=n_patients, n_encounters=n_encounters, seed=42)
        gen_sec = time.perf_counter() - t0

        t1 = time.perf_counter()
        con = duckdb.connect(":memory:")
        try:
            register_synthea_tables(con, tables)
            con.execute(sql_script)
            episodes_df = con.execute("SELECT * FROM clinical_episodes").df()
        finally:
            con.close()
        duckdb_sec = time.perf_counter() - t1

        t2 = time.perf_counter()
        valid_df, _, audit = audit_encounter_contracts(episodes_df)
        contract_sec = time.perf_counter() - t2

        t3 = time.perf_counter()
        psi_mon = compute_care_gap_psi_monitor(valid_df)
        psi_sec = time.perf_counter() - t3

        total_sec = time.perf_counter() - t_start
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        results.append(
            {
                "n_patients": int(n_patients),
                "n_encounters": int(len(valid_df)),
                "generate_sec": round(gen_sec, 3),
                "duckdb_sql_sec": round(duckdb_sec, 3),
                "contract_audit_sec": round(contract_sec, 3),
                "psi_monitor_sec": round(psi_sec, 3),
                "total_sec": round(total_sec, 3),
                "encounters_per_sec": round(len(valid_df) / max(total_sec, 1e-6), 1),
                "peak_memory_mb": round(peak_bytes / (1024.0 * 1024.0), 2),
                "contract_pass_rate_pct": audit["pass_rate_pct"],
                "max_psi": psi_mon["max_psi"],
            }
        )

    payload = {
        "benchmark_version": "1.0",
        "scales": results,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Synthea EHR scale & throughput benchmark.")
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=[10000, 60000, 150000],
        help="Encounter counts to benchmark.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "assets" / "benchmark_results.json",
        help="Output JSON path.",
    )
    args = parser.parse_args()
    summary = run_scale_benchmark(encounter_sizes=args.sizes, output_path=args.out)
    for row in summary["scales"]:
        print(
            f"Scale {row['n_encounters']:,} enc / {row['n_patients']:,} pat | "
            f"Total={row['total_sec']:.2f}s ({row['encounters_per_sec']:,.1f} enc/s) | "
            f"DuckDB={row['duckdb_sql_sec']:.2f}s | Contracts={row['contract_audit_sec']:.2f}s | "
            f"PeakMem={row['peak_memory_mb']:.1f} MB"
        )


if __name__ == "__main__":
    main()
