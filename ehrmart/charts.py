"""Publication-grade matplotlib charts for the Synthea Care-Gap Clinical Cockpit."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from ehrmart.analytics import simulate_care_coordinator_capacity  # noqa: E402

plt.rcParams["text.parse_math"] = False
plt.rcParams["font.family"] = "DejaVu Sans"
plt.rcParams["axes.edgecolor"] = "#CBD5E1"
plt.rcParams["axes.linewidth"] = 0.8


def generate_all_charts(
    snapshot: Dict[str, Any],
    patient_df: pd.DataFrame,
    lod_df: pd.DataFrame,
    images_dir: Path,
) -> list[Path]:
    """Generate all cockpit charts and return their paths."""
    images_dir.mkdir(parents=True, exist_ok=True)
    paths = [
        _plot_nested_lod_vs_naive(snapshot, images_dir / "01_nested_lod_vs_naive_payer_gap.png"),
        _plot_condition_care_gap_matrix(lod_df, images_dir / "02_condition_care_gap_heatmap.png"),
        _plot_risk_decile_er_burden(snapshot, images_dir / "03_risk_decile_er_burden.png"),
        _plot_capacity_simulator(patient_df, images_dir / "04_care_coordinator_capacity_simulator.png"),
    ]
    if "data_contract_audit" in snapshot and "care_gap_psi_monitor" in snapshot:
        paths.append(
            _plot_loinc_contract_and_psi_drift(
                snapshot, images_dir / "05_loinc_contract_and_psi_drift.png"
            )
        )
    return paths


def _plot_nested_lod_vs_naive(snapshot: Dict[str, Any], out_path: Path) -> Path:
    df = pd.DataFrame(snapshot["payer_benchmarks"]).sort_values("nested_hba1c_pct", ascending=True)
    y = np.arange(len(df))

    fig, ax = plt.subplots(figsize=(11.5, 6.2), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F8FAFC")

    # Dumbbell connector lines
    for idx, row in enumerate(df.itertuples()):
        ax.plot(
            [row.nested_hba1c_pct, row.naive_hba1c_pct],
            [idx, idx],
            color="#94A3B8",
            linewidth=2.8,
            zorder=2,
        )

    ax.scatter(
        df["nested_hba1c_pct"],
        y,
        color="#0F766E",
        s=125,
        zorder=4,
        label="Patient-Deduplicated Nested LOD: FIXED/INCLUDE (%)",
    )
    ax.scatter(
        df["naive_hba1c_pct"],
        y,
        color="#DC2626",
        s=125,
        marker="D",
        zorder=4,
        label="Naive Encounter Average: AVG(Flag) (%)",
    )

    max_x = float(df["naive_hba1c_pct"].max())
    for idx, row in enumerate(df.itertuples()):
        ax.text(
            row.nested_hba1c_pct - 1.1,
            idx,
            f"{row.nested_hba1c_pct:.1f}%",
            va="center",
            ha="right",
            fontsize=9.2,
            fontweight="bold",
            color="#0F766E",
        )
        ax.text(
            row.naive_hba1c_pct + 1.1,
            idx,
            f"{row.naive_hba1c_pct:.1f}% (+{row.hba1c_distortion_pp:.1f} pp bias)",
            va="center",
            ha="left",
            fontsize=9.0,
            fontweight="bold",
            color="#B91C1C",
        )

    ax.set_yticks(y)
    ax.set_yticklabels(df["payer_name"], fontsize=10.5, fontweight="bold", color="#1E293B")
    ax.set_xlim(0, max_x + 17.5)
    ax.set_ylim(-0.65, len(df) - 0.35)
    ax.set_xlabel("Uncontrolled HbA1c (>= 9.0%) Rate (%)", fontsize=10.5, fontweight="bold", color="#334155")
    ax.grid(axis="x", linestyle="--", alpha=0.5, color="#CBD5E1", zorder=1)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    ax.set_title(
        "Nested Tableau LOD vs. Naive Encounter Average by Payer",
        fontsize=14,
        fontweight="bold",
        color="#0F172A",
        loc="left",
        pad=26,
    )
    max_distortion = float(df["hba1c_distortion_pp"].max())
    fig.text(
        0.125,
        0.905,
        (
            f"Repeat-visit uncontrolled patients inflate naive encounter benchmarks by up to "
            f"+{max_distortion:.1f} pp over true patient rates"
        ),
        fontsize=10,
        color="#475569",
    )
    ax.legend(loc="lower right", frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=9.5)
    fig.tight_layout(rect=[0, 0, 1, 0.89])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def _plot_condition_care_gap_matrix(lod_df: pd.DataFrame, out_path: Path) -> Path:
    cond_summary = (
        lod_df.groupby(["condition_code", "condition_name"], as_index=False)
        .apply(
            lambda g: pd.Series(
                {
                    "Nested HbA1c >=9%": float(
                        np.average(g["nested_lod_hba1c_pct"], weights=g["unique_patients"])
                    ),
                    "Naive HbA1c >=9%": float(
                        np.average(g["naive_encounter_hba1c_pct"], weights=g["total_encounters"])
                    ),
                    "Nested BP >=140/90": float(np.average(g["nested_lod_bp_pct"], weights=g["unique_patients"])),
                    "Med Adherence Gap": float(np.average(g["patient_med_gap_pct"], weights=g["unique_patients"])),
                    "ER Visit Rate": float(np.average(g["er_visit_rate_pct"], weights=g["total_encounters"])),
                }
            ),
            include_groups=False,
        )
        .reset_index(drop=True)
    )
    short_names = {
        "Type 2 Diabetes Mellitus": "Type 2 Diabetes",
        "Essential Hypertension": "Hypertension",
        "Chronic Kidney Disease": "CKD",
        "Chronic Obstructive Pulmonary Disease": "COPD",
    }
    cond_summary["label"] = cond_summary["condition_name"].map(lambda x: short_names.get(x, x))
    metrics = [
        "Nested HbA1c >=9%",
        "Naive HbA1c >=9%",
        "Nested BP >=140/90",
        "Med Adherence Gap",
        "ER Visit Rate",
    ]
    mat = cond_summary[metrics].to_numpy()

    fig, ax = plt.subplots(figsize=(11.0, 5.6), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")
    im = ax.imshow(mat, cmap="YlOrRd", aspect="auto", vmin=5.0, vmax=max(55.0, float(mat.max())))

    ax.set_xticks(np.arange(len(metrics)))
    ax.set_xticklabels(metrics, fontsize=10, fontweight="bold", color="#1E293B")
    ax.set_yticks(np.arange(len(cond_summary)))
    ax.set_yticklabels(cond_summary["label"], fontsize=10.5, fontweight="bold", color="#1E293B")

    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            val = mat[i, j]
            text_color = "#FFFFFF" if val >= 36.0 else "#0F172A"
            ax.text(
                j,
                i,
                f"{val:.1f}%",
                ha="center",
                va="center",
                color=text_color,
                fontsize=10.5,
                fontweight="bold",
            )

    cbar = fig.colorbar(im, ax=ax, fraction=0.032, pad=0.03)
    cbar.set_label("Prevalence / Rate (%)", fontsize=9.5, color="#334155")

    ax.set_title(
        "Chronic Condition Pathway Care-Gap & Utilization Matrix",
        fontsize=14,
        fontweight="bold",
        color="#0F172A",
        loc="left",
        pad=24,
    )
    fig.text(
        0.125,
        0.90,
        "LOINC 4548-4 (HbA1c), 8480-6/8462-4 (BP), medication adherence, and emergency visit intensity",
        fontsize=9.8,
        color="#475569",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.88])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def _plot_risk_decile_er_burden(snapshot: Dict[str, Any], out_path: Path) -> Path:
    df = pd.DataFrame(snapshot["risk_decile_summary"]).sort_values("patient_risk_decile")
    deciles = df["patient_risk_decile"].to_numpy()
    er_visits = df["total_er_visits"].to_numpy()
    uncontrolled_hba1c = df["uncontrolled_hba1c_pct"].to_numpy()
    uncontrolled_bp = df["uncontrolled_bp_pct"].to_numpy()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.4), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")

    # Panel 1: Total ER Visits by Patient Risk Decile
    ax1.set_facecolor("#F8FAFC")
    colors = ["#94A3B8" if d < 9 else "#DC2626" for d in deciles]
    bars = ax1.bar(deciles, er_visits, color=colors, width=0.68, zorder=3)
    for b, val in zip(bars, er_visits):
        ax1.text(
            b.get_x() + b.get_width() / 2.0,
            val + max(er_visits) * 0.02,
            f"{int(val):,}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color="#1E293B",
        )
    ax1.set_xticks(deciles)
    ax1.set_ylim(0, max(er_visits) * 1.16)
    ax1.set_xlabel("Patient Risk Decile (1 = Lowest, 10 = Highest)", fontsize=9.8, fontweight="bold")
    ax1.set_ylabel("Total Longitudinal ER Visits", fontsize=9.8, fontweight="bold")
    ax1.set_title("ER Visit Concentration (Deciles 9-10 Highlighted)", fontsize=11.2, fontweight="bold", pad=10)
    ax1.grid(axis="y", linestyle="--", alpha=0.5, zorder=1)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Panel 2: Uncontrolled HbA1c & BP prevalence across Risk Deciles
    ax2.set_facecolor("#F8FAFC")
    ax2.plot(
        deciles,
        uncontrolled_hba1c,
        marker="o",
        linewidth=2.5,
        color="#0F766E",
        label="Uncontrolled HbA1c >= 9.0%",
    )
    ax2.plot(
        deciles,
        uncontrolled_bp,
        marker="s",
        linewidth=2.5,
        color="#D97706",
        label="Uncontrolled BP >= 140/90",
    )
    ax2.axvspan(8.5, 10.5, color="#FEE2E2", alpha=0.45, label="Outreach Target Tier (Deciles 9-10)")
    ax2.set_xticks(deciles)
    ax2.set_ylim(0, 105)
    ax2.set_xlabel("Patient Risk Decile (1 = Lowest, 10 = Highest)", fontsize=9.8, fontweight="bold")
    ax2.set_ylabel("Patient Cohort Prevalence (%)", fontsize=9.8, fontweight="bold")
    ax2.set_title("Glycemic & BP Care-Gap Escalation by Decile", fontsize=11.2, fontweight="bold", pad=10)
    ax2.grid(True, linestyle="--", alpha=0.5)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper left", fontsize=8.5, frameon=True, facecolor="#FFFFFF")

    fig.suptitle(
        "Patient Risk Stratification: Care-Gap Severity & ER Utilization Concentration",
        fontsize=13.5,
        fontweight="bold",
        color="#0F172A",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.92])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def _plot_capacity_simulator(patient_df: pd.DataFrame, out_path: Path) -> Path:
    call_rates = [8, 12, 16, 18, 22, 26, 30, 34]
    decile_cutoffs = [
        (10, "Target Decile 10 (Top 10%)", "#0F766E"),
        (9, "Target Deciles 9-10 (Top 20%)", "#2563EB"),
        (8, "Target Deciles 8-10 (Top 30%)", "#D97706"),
        (7, "Target Deciles 7-10 (Top 40%)", "#7C3AED"),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.4), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")
    ax1.set_facecolor("#F8FAFC")
    ax2.set_facecolor("#F8FAFC")

    for cutoff, label, color in decile_cutoffs:
        er_avoided = []
        savings_k = []
        for calls in call_rates:
            res = simulate_care_coordinator_capacity(
                patient_df,
                outreach_calls_per_nurse_day=calls,
                target_min_decile=cutoff,
            )
            er_avoided.append(res["projected_er_visits_avoided"])
            savings_k.append(res["projected_payer_cost_savings_usd"] / 1000.0)

        ax1.plot(call_rates, er_avoided, marker="o", linewidth=2.3, color=color, label=label)
        ax2.plot(call_rates, savings_k, marker="s", linewidth=2.3, color=color, label=label)

    ax1.axvline(18, color="#64748B", linestyle=":", linewidth=1.5, label="Baseline (18 calls/day)")
    ax2.axvline(18, color="#64748B", linestyle=":", linewidth=1.5, label="Baseline (18 calls/day)")

    ax1.set_xlabel("Outreach Calls per Nurse / Day (4 RN FTE, 10 Touches/Patient)", fontsize=9.5, fontweight="bold")
    ax1.set_ylabel("Projected Preventable ER Visits Avoided", fontsize=9.8, fontweight="bold")
    ax1.set_title("Preventable ER Visits Avoided vs. Call Capacity", fontsize=11.0, fontweight="bold", pad=10)
    ax1.grid(True, linestyle="--", alpha=0.5)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    ax2.set_xlabel("Outreach Calls per Nurse / Day (4 RN FTE, 10 Touches/Patient)", fontsize=9.5, fontweight="bold")
    ax2.set_ylabel("Projected Annual Payer Cost Savings ($ Thousands)", fontsize=9.8, fontweight="bold")
    ax2.set_title("Annual Payer Cost Savings vs. Target Risk Cohort", fontsize=11.0, fontweight="bold", pad=10)
    ax2.grid(True, linestyle="--", alpha=0.5)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.935),
        ncol=5,
        fontsize=8.3,
        frameon=True,
        facecolor="#FFFFFF",
        edgecolor="#E2E8F0",
    )
    fig.suptitle(
        "Care-Coordinator Capacity Parameter Simulator (Outreach Calls x Target High-Risk Decile)",
        fontsize=13.2,
        fontweight="bold",
        color="#0F172A",
        y=0.985,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.87])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def _plot_loinc_contract_and_psi_drift(snapshot: Dict[str, Any], out_path: Path) -> Path:
    audit = snapshot["data_contract_audit"]
    psi_mon = snapshot["care_gap_psi_monitor"]
    traj = pd.DataFrame(psi_mon["quarterly_trajectory"])
    dims = psi_mon["dimensions"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.8), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")

    # Left panel: Quarter-over-Quarter PSI Drift Trajectory
    ax1.set_facecolor("#F8FAFC")
    x = np.arange(len(traj))
    ax1.axhspan(0.0, 0.10, color="#DCFCE7", alpha=0.45, zorder=1)
    ax1.axhline(0.10, color="#D97706", linestyle="--", linewidth=1.4, zorder=2)
    ax1.axhline(0.25, color="#DC2626", linestyle="--", linewidth=1.4, zorder=2)

    ax1.plot(
        x,
        traj["psi_hba1c"],
        marker="o",
        linewidth=2.2,
        color="#0F766E",
        label=f"Uncontrolled HbA1c (Q4 PSI={dims['uncontrolled_hba1c']['psi']:.4f})",
        zorder=4,
    )
    ax1.plot(
        x,
        traj["psi_bp"],
        marker="s",
        linewidth=2.2,
        color="#2563EB",
        label=f"Uncontrolled BP (Q4 PSI={dims['uncontrolled_bp']['psi']:.4f})",
        zorder=4,
    )
    ax1.plot(
        x,
        traj["psi_payer_mix"],
        marker="^",
        linewidth=2.2,
        color="#7C3AED",
        label=f"Payer Mix (Q4 PSI={dims['payer_mix']['psi']:.4f})",
        zorder=4,
    )

    if len(x) > 0:
        ax1.axvspan(len(x) - 1.35, len(x) - 0.65, color="#E0F2FE", alpha=0.55, zorder=1)

    ax1.text(
        0.05,
        0.106,
        "Moderate Shift Threshold (PSI = 0.10)",
        fontsize=8.3,
        color="#B45309",
        fontweight="bold",
    )
    ax1.text(
        0.05,
        0.256,
        "Significant Drift Threshold (PSI = 0.25)",
        fontsize=8.3,
        color="#B91C1C",
        fontweight="bold",
    )

    ax1.set_xticks(x)
    ax1.set_xticklabels(traj["quarter"], rotation=25, ha="right", fontsize=8.8, fontweight="bold", color="#1E293B")
    ax1.set_ylim(-0.01, 0.30)
    ax1.set_ylabel("Population Stability Index (PSI)", fontsize=9.8, fontweight="bold", color="#334155")
    ax1.set_xlabel("Clinical Quarter (vs. Baseline Q1-Q3)", fontsize=9.8, fontweight="bold", color="#334155")
    ax1.set_title("Quarter-over-Quarter Care-Gap PSI Drift Monitor", fontsize=11.2, fontweight="bold", pad=10)
    ax1.grid(True, linestyle="--", alpha=0.45, zorder=1)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="center left", bbox_to_anchor=(0.02, 0.56), fontsize=8.3, frameon=True, facecolor="#FFFFFF")

    # Right panel: Baseline Q1-Q3 vs Recent Q4 Rates & Payer Mix
    ax2.set_facecolor("#F8FAFC")
    payer_rows = {r["payer_name"]: r for r in psi_mon["payer_mix_comparison"]}
    comp_labels = [
        "Uncontrolled HbA1c >=9%",
        "Uncontrolled BP >=140/90",
        "Medicare Share",
        "Medicaid Share",
        "BlueCross Share",
        "Self-Pay Share",
    ]
    baseline_vals = [
        dims["uncontrolled_hba1c"]["baseline_rate_pct"],
        dims["uncontrolled_bp"]["baseline_rate_pct"],
        payer_rows.get("Medicare", {}).get("baseline_q1_q3_pct", 0.0),
        payer_rows.get("Medicaid", {}).get("baseline_q1_q3_pct", 0.0),
        payer_rows.get("BlueCross", {}).get("baseline_q1_q3_pct", 0.0),
        payer_rows.get("Self-Pay", {}).get("baseline_q1_q3_pct", 0.0),
    ]
    recent_vals = [
        dims["uncontrolled_hba1c"]["recent_rate_pct"],
        dims["uncontrolled_bp"]["recent_rate_pct"],
        payer_rows.get("Medicare", {}).get("recent_q4_pct", 0.0),
        payer_rows.get("Medicaid", {}).get("recent_q4_pct", 0.0),
        payer_rows.get("BlueCross", {}).get("recent_q4_pct", 0.0),
        payer_rows.get("Self-Pay", {}).get("recent_q4_pct", 0.0),
    ]

    y = np.arange(len(comp_labels))
    bar_h = 0.36
    ax2.barh(
        y + bar_h / 2,
        baseline_vals,
        height=bar_h,
        color="#64748B",
        label=f"Baseline Q1-Q3 ({psi_mon['baseline_encounters']:,} enc)",
        zorder=3,
    )
    ax2.barh(
        y - bar_h / 2,
        recent_vals,
        height=bar_h,
        color="#0F766E",
        label=f"Recent {psi_mon['recent_quarter']} ({psi_mon['recent_encounters']:,} enc)",
        zorder=3,
    )

    for idx, (b_val, r_val) in enumerate(zip(baseline_vals, recent_vals)):
        ax2.text(
            b_val + 0.8,
            idx + bar_h / 2,
            f"{b_val:.1f}%",
            va="center",
            ha="left",
            fontsize=8.0,
            color="#334155",
        )
        ax2.text(
            r_val + 0.8,
            idx - bar_h / 2,
            f"{r_val:.1f}%",
            va="center",
            ha="left",
            fontsize=8.0,
            fontweight="bold",
            color="#0F766E",
        )

    ax2.set_yticks(y)
    ax2.set_yticklabels(comp_labels, fontsize=9.0, fontweight="bold", color="#1E293B")
    ax2.invert_yaxis()
    max_bar = max(max(baseline_vals), max(recent_vals), 10.0)
    ax2.set_xlim(0, max_bar + 12.0)
    ax2.set_xlabel("Encounter Share / Rate (%)", fontsize=9.8, fontweight="bold", color="#334155")
    ax2.set_title(
        f"Baseline Q1-Q3 vs. {psi_mon['recent_quarter']} Distribution Stability",
        fontsize=11.2,
        fontweight="bold",
        pad=10,
    )
    ax2.grid(axis="x", linestyle="--", alpha=0.45, zorder=1)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="lower right", fontsize=8.3, frameon=True, facecolor="#FFFFFF")

    fig.suptitle(
        "Pydantic v2 LOINC Data Contracts & Care-Gap PSI Drift Governance",
        fontsize=13.5,
        fontweight="bold",
        color="#0F172A",
        y=0.98,
    )
    fig.text(
        0.5,
        0.922,
        (
            f"Contract Audit: {audit['valid_records']:,}/{audit['total_audited']:,} encounters passed "
            f"({audit['pass_rate_pct']:.2f}%, {audit['quarantined_records']} quarantined) | "
            f"Q4 vs Q1-Q3 Max PSI = {psi_mon['max_psi']:.4f} ({psi_mon['overall_status']})"
        ),
        ha="center",
        fontsize=9.6,
        color="#475569",
    )
    fig.tight_layout(rect=[0, 0, 1, 0.89])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path
