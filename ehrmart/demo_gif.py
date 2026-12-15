"""Build an animated executive walkthrough GIF (images/demo.gif) from verified cockpit charts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from PIL import Image, ImageDraw, ImageFont


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _compose_slide(
    width: int,
    height: int,
    step_badge: str,
    title: str,
    subtitle: str,
    kpi_chips: list[tuple[str, str]],
    chart_path: Path | None,
) -> Image.Image:
    canvas = Image.new("RGB", (width, height), "#F8FAFC")
    draw = ImageDraw.Draw(canvas)

    # Top header banner
    draw.rectangle([0, 0, width, 98], fill="#0F172A")
    draw.rectangle([0, 94, width, 98], fill="#0F766E")

    f_badge = _load_font(15, bold=True)
    f_title = _load_font(26, bold=True)
    f_sub = _load_font(16, bold=False)
    f_chip_lbl = _load_font(13, bold=True)
    f_chip_val = _load_font(20, bold=True)

    # Step badge pill
    draw.rounded_rectangle([28, 18, 220, 44], radius=12, fill="#0F766E")
    draw.text((40, 23), step_badge, fill="#FFFFFF", font=f_badge)

    draw.text((236, 14), title, fill="#FFFFFF", font=f_title)
    draw.text((28, 56), subtitle, fill="#CBD5E1", font=f_sub)

    # KPI chip strip
    chip_y0, chip_y1 = 112, 174
    n_chips = len(kpi_chips)
    if n_chips > 0:
        margin_x = 28
        gap = 14
        chip_w = (width - 2 * margin_x - gap * (n_chips - 1)) // n_chips
        for idx, (lbl, val) in enumerate(kpi_chips):
            x0 = margin_x + idx * (chip_w + gap)
            x1 = x0 + chip_w
            draw.rounded_rectangle([x0, chip_y0, x1, chip_y1], radius=8, fill="#FFFFFF", outline="#CBD5E1", width=1)
            draw.text((x0 + 14, chip_y0 + 10), lbl, fill="#475569", font=f_chip_lbl)
            draw.text((x0 + 14, chip_y0 + 31), val, fill="#0F172A", font=f_chip_val)

    # Chart showcase area
    box_top = 188
    box_bottom = height - 24
    box_left = 28
    box_right = width - 28
    draw.rounded_rectangle(
        [box_left, box_top, box_right, box_bottom],
        radius=10,
        fill="#FFFFFF",
        outline="#CBD5E1",
        width=1,
    )

    if chart_path is not None and chart_path.exists():
        chart_img = Image.open(chart_path).convert("RGB")
        avail_w = box_right - box_left - 24
        avail_h = box_bottom - box_top - 20
        scale = min(avail_w / chart_img.width, avail_h / chart_img.height)
        new_w = max(1, int(chart_img.width * scale))
        new_h = max(1, int(chart_img.height * scale))
        resized = chart_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
        paste_x = box_left + (box_right - box_left - new_w) // 2
        paste_y = box_top + (box_bottom - box_top - new_h) // 2
        canvas.paste(resized, (paste_x, paste_y))

    return canvas


def build_demo_gif(
    snapshot: Dict[str, Any] | None = None,
    images_dir: Path | None = None,
    out_path: Path | None = None,
) -> Path:
    """Generate ``images/demo.gif`` illustrating all 5 clinical cockpit workflows."""
    root = Path(__file__).resolve().parent.parent
    resolved_images = images_dir or (root / "images")
    resolved_out = out_path or (resolved_images / "demo.gif")
    if snapshot is None:
        snapshot = json.loads((root / "assets" / "readout_snapshot.json").read_text(encoding="utf-8"))

    cs = snapshot["cohort_summary"]
    audit = snapshot.get("data_contract_audit", {})
    psi = snapshot.get("care_gap_psi_monitor", {})
    sim = snapshot.get("default_capacity_simulation", {})

    w, h = 1200, 680
    slides = [
        (
            "1 / 5  NESTED LOD",
            "Patient-Deduplicated Nested LOD vs. Naive Encounter Bias",
            "Repeat-visit uncontrolled patients inflate naive HbA1c benchmarks by +18.56 pp",
            [
                ("CHRONIC COHORT", f"{cs['unique_patients']:,} pat / {cs['total_encounters']:,} enc"),
                ("NESTED LOD HbA1c", f"{cs['patient_nested_uncontrolled_hba1c_pct']:.2f}%"),
                ("NAIVE ENCOUNTER", f"{cs['naive_encounter_uncontrolled_hba1c_pct']:.2f}%"),
                ("REPEAT-VISIT BIAS", f"+{cs['overall_hba1c_naive_distortion_pp']:.2f} pp"),
            ],
            resolved_images / "01_nested_lod_vs_naive_payer_gap.png",
        ),
        (
            "2 / 5  CARE-GAP MATRIX",
            "Chronic Condition LOINC Care-Gap & Utilization Matrix",
            "T2D, Hypertension, CKD, and COPD stratified by HbA1c (4548-4), BP (8480-6/8462-4) & ER Rate",
            [
                ("CHRONIC PATHWAYS", f"{cs['conditions_count']} conditions / {cs['payers_count']} payers"),
                ("NESTED BP >=140/90", f"{cs['patient_nested_uncontrolled_bp_pct']:.2f}%"),
                ("MED ADHERENCE GAP", f"{cs['patient_med_adherence_gap_pct']:.2f}%"),
                ("ER UTILIZATION", f"{cs['total_er_visits']:,} visits ({cs['er_visit_rate_pct']:.2f}%)"),
            ],
            resolved_images / "02_condition_care_gap_heatmap.png",
        ),
        (
            "3 / 5  RISK DECILES",
            "Risk Decile ER Burden Concentration (Deciles 9-10 Target)",
            "Top 20% highest-risk patients (Deciles 9-10) drive 66.9% of longitudinal ER visits",
            [
                ("TOTAL CLAIM SPEND", f"${cs['total_claim_cost_usd'] / 1e6:.2f}M"),
                ("DECILES 9-10 TIER", "1,300 high-risk patients"),
                ("TOP-TIER ER BURDEN", "6,092 ER visits (66.9%)"),
                ("MEAN ER COST", f"${sim.get('mean_er_visit_cost_usd', 2787.94):,.2f}"),
            ],
            resolved_images / "03_risk_decile_er_burden.png",
        ),
        (
            "4 / 5  OUTREACH ROI",
            "Care-Coordinator Capacity Simulator & Payer Savings",
            "4 RN FTE at 18 calls/day targeting Deciles 9-10 prevents 1,705.8 ER visits/year",
            [
                ("OUTREACH CAPACITY", f"{sim.get('annual_outreach_call_capacity', 18000):,} calls/yr"),
                ("PATIENTS ENGAGED", f"{sim.get('patients_engaged', 1300):,} high-risk"),
                ("ER VISITS AVOIDED", f"{sim.get('projected_er_visits_avoided', 1705.8):,.1f}"),
                ("PROJECTED SAVINGS", f"${sim.get('projected_payer_cost_savings_usd', 4755659.79) / 1e6:.2f}M"),
            ],
            resolved_images / "04_care_coordinator_capacity_simulator.png",
        ),
        (
            "5 / 5  GOVERNANCE",
            "Pydantic v2 LOINC Contracts & Care-Gap QoQ PSI Drift",
            "100.0% LOINC contract pass across 60,000 encounters; Stable QoQ PSI <= 0.000649",
            [
                ("LOINC PASS RATE", f"{audit.get('pass_rate_pct', 100.0):.2f}%"),
                ("RECORDS AUDITED", f"{audit.get('valid_records', 60000):,}"),
                ("QUARANTINED", f"{audit.get('quarantined_records', 0):,}"),
                ("MAX QOQ PSI", f"{psi.get('max_psi', 0.000649):.6f} ({psi.get('overall_status', 'Stable')})"),
            ],
            resolved_images / "05_loinc_contract_and_psi_drift.png",
        ),
    ]

    frames = [
        _compose_slide(w, h, badge, title, sub, chips, img_path).convert(
            "P", palette=Image.Palette.ADAPTIVE, colors=256
        )
        for badge, title, sub, chips, img_path in slides
    ]

    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        resolved_out,
        save_all=True,
        append_images=frames[1:],
        duration=2200,
        loop=0,
        optimize=True,
    )
    return resolved_out


if __name__ == "__main__":
    out = build_demo_gif()
    print(f"Generated demo GIF at {out} ({out.stat().st_size:,} bytes)")
