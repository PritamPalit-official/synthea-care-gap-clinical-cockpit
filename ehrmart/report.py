"""Self-contained printable Clinical Audit HTML Report generator."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import pandas as pd


def render_clinical_audit_html(
    snapshot: Dict[str, Any],
    quarantine_df: pd.DataFrame | None = None,
    loinc_summary: Dict[str, Any] | None = None,
    title: str = "Synthea Care-Gap & LOINC Data Contract Clinical Audit Report",
) -> str:
    """Render a self-contained, print-ready HTML clinical audit report from a cockpit snapshot."""
    cs = snapshot["cohort_summary"]
    audit = snapshot.get("data_contract_audit", {})
    psi = snapshot.get("care_gap_psi_monitor", {})
    sim = snapshot.get("default_capacity_simulation", {})
    payer_rows = snapshot.get("payer_benchmarks", [])
    decile_rows = snapshot.get("risk_decile_summary", [])
    traj_rows = psi.get("quarterly_trajectory", [])
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    payer_trs = "\n".join(
        f"<tr>"
        f"<td>{html.escape(str(r['payer_name']))}</td>"
        f"<td class='num'>{int(r['unique_patients']):,}</td>"
        f"<td class='num'>{int(r['total_encounters']):,}</td>"
        f"<td class='num'>{float(r['avg_visits_per_patient']):.2f}</td>"
        f"<td class='num'><strong>{float(r['nested_hba1c_pct']):.2f}%</strong></td>"
        f"<td class='num'>{float(r['naive_hba1c_pct']):.2f}%</td>"
        f"<td class='num badge-warn'>+{float(r['hba1c_distortion_pp']):.2f} pp</td>"
        f"<td class='num'>{float(r['nested_bp_pct']):.2f}%</td>"
        f"<td class='num'>{float(r['er_rate_pct']):.2f}%</td>"
        f"</tr>"
        for r in payer_rows
    )

    decile_trs = "\n".join(
        f"<tr class='{'highlight-row' if int(r['patient_risk_decile']) >= 9 else ''}'>"
        f"<td class='num'>Decile {int(r['patient_risk_decile'])}</td>"
        f"<td class='num'>{int(r['patients']):,}</td>"
        f"<td class='num'>{float(r['avg_risk_score']):.2f}</td>"
        f"<td class='num'>{float(r['uncontrolled_hba1c_pct']):.2f}%</td>"
        f"<td class='num'>{float(r['uncontrolled_bp_pct']):.2f}%</td>"
        f"<td class='num'>{float(r['avg_er_visits']):.2f}</td>"
        f"<td class='num'>{int(r['total_er_visits']):,}</td>"
        f"<td class='num'>${float(r['total_er_cost_usd']):,.2f}</td>"
        f"</tr>"
        for r in decile_rows
    )

    psi_trs = "\n".join(
        f"<tr>"
        f"<td>{html.escape(str(q['quarter']))}</td>"
        f"<td>{html.escape(str(q.get('window_role', '')))}</td>"
        f"<td class='num'>{int(q['encounters']):,}</td>"
        f"<td class='num'>{float(q['uncontrolled_hba1c_pct']):.2f}%</td>"
        f"<td class='num'>{float(q['uncontrolled_bp_pct']):.2f}%</td>"
        f"<td class='num'>{float(q['psi_hba1c']):.6f}</td>"
        f"<td class='num'>{float(q['psi_bp']):.6f}</td>"
        f"<td class='num'>{float(q['psi_payer_mix']):.6f}</td>"
        f"<td><span class='pill'>{html.escape(str(q['drift_status']))}</span></td>"
        f"</tr>"
        for q in traj_rows
    )

    violations = audit.get("violations_by_field", {})
    if violations:
        violations_html = "<ul>" + "".join(
            f"<li><code>{html.escape(str(k))}</code>: {int(v):,} violations</li>"
            for k, v in violations.items()
        ) + "</ul>"
    else:
        violations_html = "<p class='ok-note'>Zero LOINC or encounter contract violations detected.</p>"

    quarantine_section = ""
    if quarantine_df is not None and not quarantine_df.empty:
        sample_q = quarantine_df.head(15)
        q_rows = "\n".join(
            f"<tr>"
            f"<td>{html.escape(str(r.get('encounter_id', '')))}</td>"
            f"<td>{html.escape(str(r.get('patient_id', '')))}</td>"
            f"<td>{html.escape(str(r.get('quarantine_reason', '')))}</td>"
            f"</tr>"
            for _, r in sample_q.iterrows()
        )
        quarantine_section = (
            f"<h3>Quarantined Encounter Sample (Top {len(sample_q)} of {len(quarantine_df)})</h3>"
            f"<table><thead><tr><th>Encounter ID</th><th>Patient ID</th><th>Reason</th></tr></thead>"
            f"<tbody>{q_rows}</tbody></table>"
        )

    loinc_block = ""
    if loinc_summary:
        counts = loinc_summary.get("counts_by_loinc", {})
        loinc_block = (
            "<div class='card'><h3>LOINC Ingestion Summary</h3>"
            f"<p>Total Observations: <strong>{loinc_summary.get('total_observations', 0):,}</strong> | "
            f"Mapped LOINC Readings: <strong>{loinc_summary.get('mapped_loinc_observations', 0):,}</strong> "
            f"(4548-4 HbA1c: {counts.get('4548-4', 0):,}, "
            f"8480-6 SBP: {counts.get('8480-6', 0):,}, "
            f"8462-4 DBP: {counts.get('8462-4', 0):,})</p></div>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)}</title>
<style>
  :root {{
    --bg: #f8fafc;
    --surface: #ffffff;
    --ink: #0f172a;
    --muted: #475569;
    --teal: #0f766e;
    --border: #cbd5e1;
    --accent: #e0f2fe;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    margin: 0;
    padding: 28px;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.48;
  }}
  .container {{ max-width: 1120px; margin: 0 auto; }}
  header {{
    background: linear-gradient(135deg, #0f172a 0%, #0f766e 100%);
    color: #fff;
    padding: 24px 28px;
    border-radius: 12px;
    margin-bottom: 20px;
  }}
  header h1 {{ margin: 0 0 6px; font-size: 1.55rem; }}
  header p {{ margin: 0; opacity: 0.9; font-size: 0.92rem; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
    gap: 12px;
    margin-bottom: 20px;
  }}
  .kpi {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
  }}
  .kpi .label {{ font-size: 0.78rem; text-transform: uppercase; color: var(--muted); font-weight: 600; }}
  .kpi .value {{ font-size: 1.45rem; font-weight: 700; color: var(--ink); margin: 4px 0; }}
  .kpi .sub {{ font-size: 0.8rem; color: var(--teal); font-weight: 600; }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 18px 20px;
    margin-bottom: 18px;
  }}
  h2 {{ margin: 0 0 12px; font-size: 1.15rem; color: #0f172a; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; }}
  h3 {{ margin: 12px 0 8px; font-size: 1rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; margin-top: 8px; }}
  th, td {{ border-bottom: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; }}
  th {{ background: #f1f5f9; font-weight: 700; color: #1e293b; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .highlight-row {{ background: #fef2f2; font-weight: 600; }}
  .badge-warn {{ color: #b91c1c; font-weight: 700; }}
  .pill {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 0.76rem;
    font-weight: 700;
    background: #dcfce7;
    color: #166534;
  }}
  .ok-note {{ color: #166534; font-weight: 600; }}
  code {{ background: #f1f5f9; padding: 2px 6px; border-radius: 4px; font-size: 0.85em; }}
  .formula {{
    background: #0f172a;
    color: #e2e8f0;
    padding: 12px 14px;
    border-radius: 8px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.86rem;
    overflow-x: auto;
  }}
  .print-btn {{
    float: right;
    background: #ffffff;
    color: #0f172a;
    border: none;
    padding: 8px 14px;
    border-radius: 6px;
    font-weight: 700;
    cursor: pointer;
  }}
  footer {{ text-align: center; font-size: 0.82rem; color: var(--muted); margin-top: 24px; }}
  @media print {{
    body {{ background: #fff; padding: 0; }}
    .print-btn {{ display: none; }}
    .card, .kpi {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <button class="print-btn" onclick="window.print()">Print / Save PDF</button>
    <h1>{html.escape(title)}</h1>
    <p>Source Mode: <strong>{html.escape(str(snapshot.get("source_mode", "synthetic")))}</strong>
       | Generated: {generated_utc}</p>
  </header>

  <section class="kpi-grid">
    <div class="kpi">
      <div class="label">Chronic Cohort</div>
      <div class="value">{int(cs['unique_patients']):,} patients</div>
      <div class="sub">{int(cs['total_encounters']):,} longitudinal encounters</div>
    </div>
    <div class="kpi">
      <div class="label">Nested LOD HbA1c &ge;9%</div>
      <div class="value">{float(cs['patient_nested_uncontrolled_hba1c_pct']):.2f}%</div>
      <div class="sub">
        Naive: {float(cs['naive_encounter_uncontrolled_hba1c_pct']):.2f}%
        (+{float(cs['overall_hba1c_naive_distortion_pp']):.2f} pp bias)
      </div>
    </div>
    <div class="kpi">
      <div class="label">LOINC Contract Audit</div>
      <div class="value">{float(audit.get('pass_rate_pct', 100.0)):.2f}%</div>
      <div class="sub">
        {int(audit.get('valid_records', cs['total_encounters'])):,} valid
        / {int(audit.get('quarantined_records', 0)):,} quarantined
      </div>
    </div>
    <div class="kpi">
      <div class="label">Care-Gap QoQ Max PSI</div>
      <div class="value">{float(psi.get('max_psi', 0.0)):.6f}</div>
      <div class="sub">Status: {html.escape(str(psi.get('overall_status', 'Stable')))} (&lt; 0.10 threshold)</div>
    </div>
    <div class="kpi">
      <div class="label">Outreach Simulator ROI</div>
      <div class="value">${float(sim.get('projected_payer_cost_savings_usd', 0.0)) / 1e6:.2f}M saved</div>
      <div class="sub">{float(sim.get('projected_er_visits_avoided', 0.0)):,.1f} preventable ER visits avoided</div>
    </div>
  </section>

  {loinc_block}

  <section class="card">
    <h2>1. Tableau Nested LOD Deduplication Benchmark</h2>
    <div class="formula">
      {{FIXED [Payer_Name], [Condition_Code] : AVG({{INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag])}})}}
    </div>
    <table>
      <thead>
        <tr>
          <th>Payer</th><th class="num">Patients</th><th class="num">Encounters</th>
          <th class="num">Avg Visits</th><th class="num">Nested LOD HbA1c</th>
          <th class="num">Naive HbA1c</th><th class="num">Distortion</th>
          <th class="num">Nested BP &ge;140/90</th><th class="num">ER Rate</th>
        </tr>
      </thead>
      <tbody>{payer_trs}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>2. LOINC EncounterRecord Data Contracts &amp; Care-Gap PSI Drift</h2>
    <p><strong>Audited:</strong> {int(audit.get('total_audited', 0)):,} |
       <strong>Valid:</strong> {int(audit.get('valid_records', 0)):,} |
       <strong>Quarantined:</strong> {int(audit.get('quarantined_records', 0)):,} |
       <strong>PSI Window:</strong> {html.escape(str(psi.get('comparison_label', 'N/A')))}</p>
    {violations_html}
    {quarantine_section}
    <table>
      <thead>
        <tr>
          <th>Quarter</th><th>Role</th><th class="num">Encounters</th>
          <th class="num">HbA1c &ge;9%</th><th class="num">BP &ge;140/90</th>
          <th class="num">PSI HbA1c</th><th class="num">PSI BP</th>
          <th class="num">PSI Payer</th><th>Status</th>
        </tr>
      </thead>
      <tbody>{psi_trs}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>3. Patient Risk Decile Stratification (Deciles 9&ndash;10 Outreach Target)</h2>
    <table>
      <thead>
        <tr>
          <th class="num">Decile</th><th class="num">Patients</th><th class="num">Avg Risk Score</th>
          <th class="num">HbA1c &ge;9%</th><th class="num">BP &ge;140/90</th>
          <th class="num">Avg ER Visits</th><th class="num">Total ER Visits</th>
          <th class="num">ER Claim Spend</th>
        </tr>
      </thead>
      <tbody>{decile_trs}</tbody>
    </table>
  </section>

  <footer>
    Synthea Longitudinal Care-Gap &amp; Chronic Disease Pathway Cockpit
    &bull; DuckDB Warehouse + Pydantic v2 LOINC Contracts + Tableau Nested LOD
  </footer>
</div>
</body>
</html>
"""


def save_clinical_audit_html(
    snapshot: Dict[str, Any],
    output_path: Path,
    quarantine_df: pd.DataFrame | None = None,
    loinc_summary: Dict[str, Any] | None = None,
) -> Path:
    """Write the Clinical Audit HTML report to ``output_path``."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    html_text = render_clinical_audit_html(
        snapshot=snapshot,
        quarantine_df=quarantine_df,
        loinc_summary=loinc_summary,
    )
    output_path.write_text(html_text, encoding="utf-8")
    return output_path
