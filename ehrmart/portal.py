"""Static interactive GitHub Pages clinical portal generator (site/index.html)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from ehrmart.report import save_clinical_audit_html

_PORTAL_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Synthea Longitudinal Care-Gap &amp; Chronic Pathway Clinical Portal</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<style>
  :root {
    --bg: #f1f5f9;
    --surface: #ffffff;
    --ink: #0f172a;
    --muted: #475569;
    --teal: #0f766e;
    --teal-soft: #ccfbf1;
    --red: #dc2626;
    --blue: #2563eb;
    --border: #cbd5e1;
  }
  * { box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.5;
  }
  .hero {
    background: linear-gradient(135deg, #0f172a 0%, #134e4a 100%);
    color: #ffffff;
    padding: 34px 24px 28px;
    border-bottom: 4px solid #14b8a6;
  }
  .container { max-width: 1220px; margin: 0 auto; padding: 0 20px; }
  .hero-top {
    display: flex; flex-wrap: wrap; justify-content: space-between;
    align-items: flex-start; gap: 16px;
  }
  .hero h1 { margin: 0 0 8px; font-size: 1.85rem; letter-spacing: -0.02em; }
  .hero p { margin: 0; color: #cbd5e1; max-width: 780px; font-size: 0.98rem; }
  .hero-actions { display: flex; gap: 10px; flex-wrap: wrap; }
  .btn {
    display: inline-flex; align-items: center; gap: 6px; padding: 10px 16px;
    border-radius: 8px; font-weight: 700; font-size: 0.9rem;
    text-decoration: none; cursor: pointer; border: none;
  }
  .btn-primary { background: #14b8a6; color: #042f2e; }
  .btn-secondary {
    background: rgba(255,255,255,0.12); color: #ffffff;
    border: 1px solid rgba(255,255,255,0.3);
  }
  main { padding: 24px 0 48px; }
  .kpi-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 14px; margin-bottom: 22px;
  }
  .kpi {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 16px 18px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  }
  .kpi-label {
    font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.04em;
    color: var(--muted); font-weight: 700;
  }
  .kpi-val { font-size: 1.6rem; font-weight: 800; margin: 4px 0; color: var(--ink); }
  .kpi-sub { font-size: 0.82rem; font-weight: 600; color: var(--teal); }
  .kpi-sub.warn { color: var(--red); }
  .grid-2 {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(520px, 1fr));
    gap: 18px; margin-bottom: 18px;
  }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 20px 22px; margin-bottom: 18px; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
  }
  .card h2 { margin: 0 0 6px; font-size: 1.15rem; }
  .card .subtitle { margin: 0 0 14px; color: var(--muted); font-size: 0.9rem; }
  .formula-box {
    background: #0f172a; color: #e2e8f0; padding: 14px 16px; border-radius: 8px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.88rem;
    overflow-x: auto; margin: 12px 0;
  }
  .controls-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 14px; background: #f8fafc; border: 1px solid #e2e8f0;
    border-radius: 10px; padding: 14px 16px; margin-bottom: 14px;
  }
  .ctrl label {
    display: block; font-size: 0.82rem; font-weight: 700; color: #334155; margin-bottom: 4px;
  }
  .ctrl input, .ctrl select { width: 100%; accent-color: var(--teal); }
  .sim-output {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 10px; margin-bottom: 14px;
  }
  .sim-pill {
    background: #f0fdfa; border: 1px solid #99f6e4; border-radius: 8px; padding: 10px 12px;
  }
  .sim-pill .s-lbl {
    font-size: 0.75rem; font-weight: 700; color: #115e59; text-transform: uppercase;
  }
  .sim-pill .s-val { font-size: 1.25rem; font-weight: 800; color: #0f172a; }
  table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
  th, td { padding: 9px 10px; border-bottom: 1px solid #e2e8f0; text-align: left; }
  th { background: #f8fafc; font-weight: 700; color: #334155; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
  .chart-div { width: 100%; height: 390px; }
  footer { text-align: center; color: var(--muted); font-size: 0.84rem; padding: 18px 0 32px; }
  @media (max-width: 640px) { .grid-2 { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<header class="hero">
  <div class="container hero-top">
    <div>
      <h1>Synthea Longitudinal Care-Gap &amp; Chronic Pathway Portal</h1>
      <p>
        MITRE Synthea Relational EHR Warehouse &bull; DuckDB Clinical Episode Mart &bull;
        Nested Tableau LOD (<code>FIXED</code>/<code>INCLUDE</code>) Deduplication &bull;
        Pydantic v2 LOINC Contracts &amp; Care-Gap QoQ PSI Governance
      </p>
    </div>
    <div class="hero-actions">
      <a class="btn btn-primary" href="clinical_audit_report.html"
         download="synthea_clinical_audit_report.html">
        Download Clinical Audit HTML
      </a>
      <a class="btn btn-secondary" href="clinical_audit_report.html" target="_blank">
        Open Printable Audit Report
      </a>
      <a class="btn btn-secondary"
         href="https://github.com/PritamPalit-official/synthea-care-gap-clinical-cockpit"
         target="_blank">
        GitHub Repository
      </a>
    </div>
  </div>
</header>

<main class="container">
  <section class="kpi-grid">
    <div class="kpi">
      <div class="kpi-label">Chronic Care Cohort</div>
      <div class="kpi-val">__UNIQUE_PATIENTS__ patients</div>
      <div class="kpi-sub">__TOTAL_ENCOUNTERS__ longitudinal encounters</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Nested LOD HbA1c &ge;9%</div>
      <div class="kpi-val">__NESTED_HBA1C__%</div>
      <div class="kpi-sub warn">Naive: __NAIVE_HBA1C__% (+__DISTORTION_PP__ pp bias)</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">LOINC Contract Audit</div>
      <div class="kpi-val">__CONTRACT_PASS__%</div>
      <div class="kpi-sub">__VALID_RECORDS__ passed / __QUARANTINED_RECORDS__ quarantined</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Care-Gap QoQ Max PSI</div>
      <div class="kpi-val">__MAX_PSI__</div>
      <div class="kpi-sub">__PSI_STATUS__ (&lt; 0.10 threshold)</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Outreach ROI (Baseline)</div>
      <div class="kpi-val">$__SAVINGS_M__M</div>
      <div class="kpi-sub">__ER_AVOIDED__ preventable ER visits avoided</div>
    </div>
  </section>

  <section class="card">
    <h2>Why Nested Tableau LODs Prevent +18.56 pp Repeat-Visit Benchmark Distortion</h2>
    <p class="subtitle">
      Poorly controlled chronic-care patients (HbA1c &ge;9.0% or BP &ge;140/90 mmHg)
      generate 2.3&times;&ndash;4.1&times; more repeat visits than controlled patients.
      Averaging encounter rows directly (<code>AVG([Uncontrolled_HbA1c_Flag])</code>)
      double-counts high utilizers and inflates rates from <strong>29.06%</strong> to
      <strong>47.62%</strong>.
    </p>
    <div class="formula-box">
      { FIXED [Payer_Name], [Condition_Code] : AVG({ INCLUDE [Patient_ID] : MAX([Uncontrolled_HbA1c_Flag]) }) }
    </div>
    <p class="subtitle" style="margin-bottom:0">
      The inner <code>INCLUDE [Patient_ID]</code> expression collapses encounters per patient
      into a single 0/1 indicator, and the outer <code>FIXED [Payer_Name], [Condition_Code]</code>
      averages unique patients per slice&mdash;matching DuckDB SQL and Pandas identically.
    </p>
  </section>

  <div class="grid-2">
    <section class="card">
      <h2>Nested LOD vs. Naive Encounter Bias by Payer</h2>
      <p class="subtitle">Patient-deduplicated prevalence vs. encounter-weighted average across 6 payers.</p>
      <div id="chart-lod" class="chart-div"></div>
    </section>
    <section class="card">
      <h2>Chronic Pathway Care-Gap Matrix</h2>
      <p class="subtitle">LOINC 4548-4 HbA1c, 8480-6/8462-4 BP, medication adherence, and ER utilization.</p>
      <div id="chart-heatmap" class="chart-div"></div>
    </section>
  </div>

  <div class="grid-2">
    <section class="card">
      <h2>Risk Decile ER Concentration (Deciles 9&ndash;10)</h2>
      <p class="subtitle">Top 20% risk tier concentrates 6,092 of 9,104 longitudinal ER visits (66.9%).</p>
      <div id="chart-deciles" class="chart-div"></div>
    </section>
    <section class="card">
      <h2>Quarter-over-Quarter Care-Gap PSI Drift</h2>
      <p class="subtitle">2025Q4 vs. Baseline 2025Q1&ndash;Q3 across HbA1c, Blood Pressure, and Payer Mix.</p>
      <div id="chart-psi" class="chart-div"></div>
    </section>
  </div>

  <section class="card">
    <h2>Interactive Care-Coordinator Outreach ROI Simulator</h2>
    <p class="subtitle">
      Adjust RN outreach cadence, target risk decile cutoff, staffing FTE, and intervention lift
      to model annual ER avoidance and payer savings.
    </p>
    <div class="controls-grid">
      <div class="ctrl">
        <label for="sim-calls">Calls / Nurse / Day: <span id="lbl-calls">18</span></label>
        <input id="sim-calls" type="range" min="8" max="36" step="2" value="18">
      </div>
      <div class="ctrl">
        <label for="sim-decile">Target High-Risk Cutoff</label>
        <select id="sim-decile">
          <option value="10">Decile 10 (Top 10%)</option>
          <option value="9" selected>Deciles 9-10 (Top 20%)</option>
          <option value="8">Deciles 8-10 (Top 30%)</option>
          <option value="7">Deciles 7-10 (Top 40%)</option>
        </select>
      </div>
      <div class="ctrl">
        <label for="sim-fte">Care Coordinator RN FTE: <span id="lbl-fte">4</span></label>
        <input id="sim-fte" type="range" min="2" max="12" step="1" value="4">
      </div>
      <div class="ctrl">
        <label for="sim-lift">ER Reduction Lift: <span id="lbl-lift">28</span>%</label>
        <input id="sim-lift" type="range" min="15" max="40" step="1" value="28">
      </div>
    </div>
    <div class="sim-output">
      <div class="sim-pill">
        <div class="s-lbl">Annual Call Capacity</div>
        <div class="s-val" id="out-cap">18,000</div>
      </div>
      <div class="sim-pill">
        <div class="s-lbl">High-Risk Engaged</div>
        <div class="s-val" id="out-eng">1,300 / 1,300</div>
      </div>
      <div class="sim-pill">
        <div class="s-lbl">ER Visits Avoided</div>
        <div class="s-val" id="out-er">1,705.8</div>
      </div>
      <div class="sim-pill">
        <div class="s-lbl">Annual Payer Savings</div>
        <div class="s-val" id="out-sav">$4,755,660</div>
      </div>
    </div>
    <div id="chart-sim" class="chart-div"></div>
  </section>

  <section class="card" id="benchmark-section">
    <h2>Warehouse &amp; LOINC Contract Scale Benchmark</h2>
    <p class="subtitle">
      End-to-end throughput across Synthea generation, DuckDB SQL warehouse,
      Pydantic v2 EncounterRecord audit, and PSI monitoring.
    </p>
    <table>
      <thead>
        <tr>
          <th class="num">Patients</th><th class="num">Encounters</th>
          <th class="num">DuckDB SQL (s)</th><th class="num">LOINC Contracts (s)</th>
          <th class="num">Total Time (s)</th><th class="num">Throughput (enc/s)</th>
          <th class="num">Peak Mem (MB)</th>
        </tr>
      </thead>
      <tbody id="bench-tbody"></tbody>
    </table>
  </section>
</main>

<footer>
  Synthea Care-Gap Clinical Cockpit &bull; Verified Snapshot &bull;
  Tableau Public LOD + DuckDB + FastAPI + GitHub Pages
</footer>

<script>
const PORTAL_DATA = __EMBEDDED_DATA__;
const snap = PORTAL_DATA.snapshot;
const bench = PORTAL_DATA.benchmarks || { scales: [] };

(function() {
  const payers = [...snap.payer_benchmarks].sort((a, b) => a.nested_hba1c_pct - b.nested_hba1c_pct);
  const y = payers.map(p => p.payer_name);
  const nested = payers.map(p => p.nested_hba1c_pct);
  const naive = payers.map(p => p.naive_hba1c_pct);
  const bias = payers.map(p => `+${p.hba1c_distortion_pp.toFixed(2)} pp bias`);

  Plotly.newPlot('chart-lod', [
    {
      type: 'bar', orientation: 'h', y, x: nested, name: 'Nested LOD (True Patient %)',
      marker: { color: '#0f766e' }
    },
    {
      type: 'bar', orientation: 'h', y, x: naive, name: 'Naive Encounter Avg (%)',
      text: bias, textposition: 'outside', marker: { color: '#dc2626' }
    }
  ], {
    barmode: 'group', margin: { l: 120, r: 85, t: 20, b: 45 },
    xaxis: { title: 'Uncontrolled HbA1c >= 9.0% (%)', range: [0, 80] },
    legend: { orientation: 'h', y: 1.12 },
    paper_bgcolor: 'transparent', plot_bgcolor: '#f8fafc'
  }, { responsive: true });
})();

(function() {
  const rows = snap.payer_condition_lod_benchmarks;
  const byCond = {};
  rows.forEach(r => {
    if (!byCond[r.condition_name]) {
      byCond[r.condition_name] = { pat: 0, enc: 0, n_a1c: 0, v_a1c: 0, n_bp: 0, med: 0, er: 0 };
    }
    const c = byCond[r.condition_name];
    c.pat += r.unique_patients;
    c.enc += r.total_encounters;
    c.n_a1c += r.nested_lod_hba1c_pct * r.unique_patients;
    c.v_a1c += r.naive_encounter_hba1c_pct * r.total_encounters;
    c.n_bp += r.nested_lod_bp_pct * r.unique_patients;
    c.med += r.patient_med_gap_pct * r.unique_patients;
    c.er += r.er_visit_rate_pct * r.total_encounters;
  });
  const condNames = Object.keys(byCond);
  const z = condNames.map(k => {
    const c = byCond[k];
    return [
      +(c.n_a1c / c.pat).toFixed(1),
      +(c.v_a1c / c.enc).toFixed(1),
      +(c.n_bp / c.pat).toFixed(1),
      +(c.med / c.pat).toFixed(1),
      +(c.er / c.enc).toFixed(1),
    ];
  });
  const cols = ['Nested HbA1c', 'Naive HbA1c', 'Nested BP', 'Med Gap', 'ER Rate'];
  Plotly.newPlot('chart-heatmap', [{
    type: 'heatmap', z, x: cols, y: condNames,
    colorscale: 'YlOrRd', text: z.map(r => r.map(v => v + '%')),
    texttemplate: '%{text}', showscale: true
  }], {
    margin: { l: 210, r: 20, t: 20, b: 45 },
    paper_bgcolor: 'transparent'
  }, { responsive: true });
})();

(function() {
  const dec = snap.risk_decile_summary;
  const x = dec.map(d => 'D' + d.patient_risk_decile);
  const er = dec.map(d => d.total_er_visits);
  const colors = dec.map(d => d.patient_risk_decile >= 9 ? '#dc2626' : '#94a3b8');
  Plotly.newPlot('chart-deciles', [{
    type: 'bar', x, y: er, marker: { color: colors },
    text: er.map(v => v.toLocaleString()), textposition: 'outside'
  }], {
    margin: { l: 55, r: 20, t: 25, b: 45 },
    yaxis: { title: 'Total Longitudinal ER Visits', range: [0, Math.max(...er) * 1.18] },
    xaxis: { title: 'Patient Risk Decile' },
    paper_bgcolor: 'transparent', plot_bgcolor: '#f8fafc'
  }, { responsive: true });
})();

(function() {
  const traj = snap.care_gap_psi_monitor.quarterly_trajectory;
  const x = traj.map(t => t.quarter);
  Plotly.newPlot('chart-psi', [
    {
      type: 'scatter', mode: 'lines+markers', x, y: traj.map(t => t.psi_hba1c),
      name: 'HbA1c PSI', line: { color: '#0f766e', width: 2.5 }
    },
    {
      type: 'scatter', mode: 'lines+markers', x, y: traj.map(t => t.psi_bp),
      name: 'BP PSI', line: { color: '#2563eb', width: 2.5 }
    },
    {
      type: 'scatter', mode: 'lines+markers', x, y: traj.map(t => t.psi_payer_mix),
      name: 'Payer Mix PSI', line: { color: '#7c3aed', width: 2.5 }
    },
    {
      type: 'scatter', mode: 'lines', x, y: x.map(() => 0.10),
      name: 'Moderate Threshold (0.10)', line: { color: '#d97706', dash: 'dash' }
    }
  ], {
    margin: { l: 60, r: 20, t: 25, b: 45 },
    yaxis: { title: 'PSI Value', range: [0, 0.12] },
    legend: { orientation: 'h', y: 1.14 },
    paper_bgcolor: 'transparent', plot_bgcolor: '#f8fafc'
  }, { responsive: true });
})();

(function() {
  const decSummary = [...snap.risk_decile_summary].sort(
    (a, b) => b.patient_risk_decile - a.patient_risk_decile
  );
  const meanErCost = snap.default_capacity_simulation.mean_er_visit_cost_usd || 2787.94;

  function computeSim(callsPerDay, minDecile, fte, liftPct) {
    const eligible = decSummary.filter(d => d.patient_risk_decile >= minDecile);
    const totalEligible = eligible.reduce((acc, d) => acc + d.patients, 0);
    const annualCap = callsPerDay * fte * 250;
    const maxReachable = Math.floor(annualCap / 10);
    let rem = Math.min(totalEligible, maxReachable);
    let engagedEr = 0;
    let engagedCount = 0;
    for (const d of eligible) {
      if (rem <= 0) break;
      const take = Math.min(rem, d.patients);
      const frac = take / d.patients;
      engagedEr += d.total_er_visits * frac;
      engagedCount += take;
      rem -= take;
    }
    const erAvoided = +(engagedEr * (liftPct / 100)).toFixed(1);
    const savings = Math.round(erAvoided * meanErCost);
    return { annualCap, totalEligible, engagedCount, erAvoided, savings };
  }

  function renderSim() {
    const calls = +document.getElementById('sim-calls').value;
    const minDec = +document.getElementById('sim-decile').value;
    const fte = +document.getElementById('sim-fte').value;
    const lift = +document.getElementById('sim-lift').value;

    document.getElementById('lbl-calls').textContent = calls;
    document.getElementById('lbl-fte').textContent = fte;
    document.getElementById('lbl-lift').textContent = lift;

    const out = computeSim(calls, minDec, fte, lift);
    document.getElementById('out-cap').textContent = out.annualCap.toLocaleString();
    document.getElementById('out-eng').textContent =
      `${out.engagedCount.toLocaleString()} / ${out.totalEligible.toLocaleString()}`;
    document.getElementById('out-er').textContent = out.erAvoided.toLocaleString(
      undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 }
    );
    document.getElementById('out-sav').textContent = '$' + out.savings.toLocaleString();

    const callGrid = [8, 12, 16, 18, 22, 26, 30, 34];
    const traces = [10, 9, 8, 7].map(d => ({
      type: 'scatter', mode: 'lines+markers',
      name: d === 10 ? 'Decile 10' : `Deciles ${d}-10`,
      x: callGrid,
      y: callGrid.map(c => computeSim(c, d, fte, lift).savings / 1e6),
      line: { width: d === minDec ? 4 : 2 }
    }));
    Plotly.react('chart-sim', traces, {
      margin: { l: 65, r: 25, t: 25, b: 45 },
      xaxis: { title: 'Outreach Calls / Nurse / Day' },
      yaxis: { title: 'Projected Annual Payer Savings ($ Millions)' },
      legend: { orientation: 'h', y: 1.14 },
      paper_bgcolor: 'transparent', plot_bgcolor: '#f8fafc'
    }, { responsive: true });
  }

  ['sim-calls', 'sim-decile', 'sim-fte', 'sim-lift'].forEach(id => {
    document.getElementById(id).addEventListener('input', renderSim);
  });
  renderSim();
})();

(function() {
  const tbody = document.getElementById('bench-tbody');
  if (!bench.scales || bench.scales.length === 0) {
    document.getElementById('benchmark-section').style.display = 'none';
    return;
  }
  tbody.innerHTML = bench.scales.map(s => `
    <tr>
      <td class="num">${s.n_patients.toLocaleString()}</td>
      <td class="num">${s.n_encounters.toLocaleString()}</td>
      <td class="num">${s.duckdb_sql_sec.toFixed(3)}</td>
      <td class="num">${s.contract_audit_sec.toFixed(3)}</td>
      <td class="num"><strong>${s.total_sec.toFixed(3)}</strong></td>
      <td class="num">${s.encounters_per_sec.toLocaleString()}</td>
      <td class="num">${s.peak_memory_mb.toFixed(1)}</td>
    </tr>
  `).join('');
})();
</script>
</body>
</html>
"""


def build_clinical_portal(
    snapshot_path: Path | None = None,
    benchmark_path: Path | None = None,
    site_dir: Path | None = None,
) -> Dict[str, Path]:
    """Generate ``site/index.html`` and ``site/clinical_audit_report.html`` for GitHub Pages."""
    root = Path(__file__).resolve().parent.parent
    resolved_snap = snapshot_path or (root / "assets" / "readout_snapshot.json")
    resolved_bench = benchmark_path or (root / "assets" / "benchmark_results.json")
    resolved_site = site_dir or (root / "site")
    resolved_site.mkdir(parents=True, exist_ok=True)

    snapshot = json.loads(resolved_snap.read_text(encoding="utf-8"))
    benchmarks = (
        json.loads(resolved_bench.read_text(encoding="utf-8"))
        if resolved_bench.exists()
        else {"scales": []}
    )

    audit_html_path = save_clinical_audit_html(
        snapshot=snapshot,
        output_path=resolved_site / "clinical_audit_report.html",
    )

    cs = snapshot["cohort_summary"]
    audit = snapshot.get("data_contract_audit", {})
    psi = snapshot.get("care_gap_psi_monitor", {})
    sim = snapshot.get("default_capacity_simulation", {})

    embedded_data = json.dumps({"snapshot": snapshot, "benchmarks": benchmarks})
    replacements = {
        "__UNIQUE_PATIENTS__": f"{int(cs['unique_patients']):,}",
        "__TOTAL_ENCOUNTERS__": f"{int(cs['total_encounters']):,}",
        "__NESTED_HBA1C__": f"{float(cs['patient_nested_uncontrolled_hba1c_pct']):.2f}",
        "__NAIVE_HBA1C__": f"{float(cs['naive_encounter_uncontrolled_hba1c_pct']):.2f}",
        "__DISTORTION_PP__": f"{float(cs['overall_hba1c_naive_distortion_pp']):.2f}",
        "__CONTRACT_PASS__": f"{float(audit.get('pass_rate_pct', 100.0)):.2f}",
        "__VALID_RECORDS__": f"{int(audit.get('valid_records', cs['total_encounters'])):,}",
        "__QUARANTINED_RECORDS__": f"{int(audit.get('quarantined_records', 0)):,}",
        "__MAX_PSI__": f"{float(psi.get('max_psi', 0.0)):.6f}",
        "__PSI_STATUS__": str(psi.get("overall_status", "Stable")),
        "__SAVINGS_M__": f"{float(sim.get('projected_payer_cost_savings_usd', 0.0)) / 1e6:.2f}",
        "__ER_AVOIDED__": f"{float(sim.get('projected_er_visits_avoided', 0.0)):,.1f}",
        "__EMBEDDED_DATA__": embedded_data,
    }
    html_content = _PORTAL_TEMPLATE
    for token, val in replacements.items():
        html_content = html_content.replace(token, val)

    index_path = resolved_site / "index.html"
    index_path.write_text(html_content, encoding="utf-8")
    return {"index": index_path, "audit_report": audit_html_path}


if __name__ == "__main__":
    paths = build_clinical_portal()
    print(f"Built GitHub Pages portal: {paths['index']} and {paths['audit_report']}")
