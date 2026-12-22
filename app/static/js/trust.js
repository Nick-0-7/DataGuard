(function () {
  let dimChart, histChart;
  let trustAssets = [];

  async function loadTrust() {
    try {
      const data = await DG.api("/api/trust");
      trustAssets = data.assets;

      const scoreEl = document.getElementById("trustOverallScore");
      scoreEl.textContent = data.overall_trust_score.toFixed(1);
      scoreEl.style.color = DG.scoreColor(data.overall_trust_score);
      document.getElementById("trustOverallTier").innerHTML = DG.trustBadge(data.overall_trust_score);
      document.getElementById("trustDisclaimer").textContent = data.disclaimer;

      renderCharts(data);
      renderTable(data.assets);
      if (data.assets.length) {
        // Auto-select lowest-trust dataset so problems jump out immediately
        const sorted = [...data.assets].sort((a, b) => a.overall_score - b.overall_score);
        showExplainability(sorted[0].asset_id);
      }
    } catch (err) {
      DG.toast(err.message, "error");
    }
  }

  function renderCharts(data) {
    if (dimChart) dimChart.destroy();
    const d = data.dimension_averages;
    dimChart = new Chart(document.getElementById("trustDimensionChart"), {
      type: "radar",
      data: {
        labels: ["Freshness (25%)", "Quality (35%)", "Lineage (20%)", "Governance (20%)"],
        datasets: [{
          label: "Average Score",
          data: [d.freshness, d.quality, d.lineage, d.governance],
          backgroundColor: "rgba(6, 182, 212, 0.22)",
          borderColor: "#0284c7",
          borderWidth: 2,
          pointBackgroundColor: "#2563eb",
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: { r: { min: 0, max: 100, ticks: { stepSize: 25 } } },
        plugins: { legend: { display: false } },
      },
    });

    if (histChart) histChart.destroy();
    histChart = new Chart(document.getElementById("trustHistoryChart"), {
      type: "line",
      data: {
        labels: data.history.map((h) => h.label.slice(5)),
        datasets: [{
          label: "Trust Score",
          data: data.history.map((h) => h.score),
          borderColor: "#10b981",
          backgroundColor: "rgba(16, 185, 129, 0.12)",
          fill: true,
          tension: 0.3,
          borderWidth: 2.5,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { min: 0, max: 100 } },
      },
    });
  }

  function _bar(val) {
    return `
      <div class="small fw-semibold">${val.toFixed(1)}</div>
      <div class="dg-score-bar" style="width:72px;"><div class="dg-score-fill" style="width:${val}%;background:${DG.scoreColor(val)};"></div></div>
    `;
  }

  function renderTable(list) {
    const tbody = document.getElementById("trustTableBody");
    tbody.innerHTML = list.map((a) => `
      <tr class="trust-row" data-id="${a.asset_id}" style="cursor:pointer;">
        <td>
          <div class="fw-bold">${DG.esc(a.asset_display_name || a.asset_name)}</div>
          <div class="dg-mono text-muted" style="font-size:11px;">${DG.esc(a.asset_name)}</div>
        </td>
        <td class="small">${DG.esc(a.business_domain)}</td>
        <td>${_bar(a.freshness_score)}</td>
        <td>${_bar(a.quality_score)}</td>
        <td>${_bar(a.lineage_score)}</td>
        <td>${_bar(a.governance_score)}</td>
        <td>${DG.trustBadge(a.overall_score)}</td>
        <td class="text-end"><button class="btn btn-sm btn-outline-primary py-0 px-2">Explain</button></td>
      </tr>
    `).join("");

    tbody.querySelectorAll(".trust-row").forEach((tr) => {
      tr.addEventListener("click", () => showExplainability(Number(tr.dataset.id)));
    });
  }

  function showExplainability(assetId) {
    const a = trustAssets.find((x) => x.asset_id === assetId);
    const panel = document.getElementById("trustDetailPanel");
    if (!a) return;

    const c = a.contributions || {};
    const deductions = a.deductions || [];
    const purposes = a.purpose_assessments || [];

    const dedHtml = deductions.length
      ? deductions.map((d) => `
        <div class="d-flex justify-content-between align-items-start gap-2 py-2 border-bottom small">
          <div>
            <div class="fw-semibold text-dark">${DG.esc(d.dimension)} <span class="text-muted">(weight ${DG.esc(d.weight)})</span></div>
            <div class="text-secondary">${DG.esc(d.reason)}</div>
          </div>
          <span class="badge text-bg-danger-subtle text-danger fw-bold">-${Number(d.points_lost).toFixed(1)} pts</span>
        </div>
      `).join("")
      : `<div class="small text-success py-2"><i class="bi bi-check-circle me-1"></i>No score deductions — all monitored dimensions are healthy.</div>`;

    const purpHtml = purposes.map((p) => `
      <div class="col-md-6">
        <div class="p-3 rounded-3 border bg-light h-100">
          <div class="d-flex justify-content-between align-items-center mb-1">
            <span class="fw-bold small">${DG.esc(p.purpose)}</span>
            ${DG.badge(p.status)}
          </div>
          <div class="dg-mono text-muted mb-1" style="font-size:10.5px;">${DG.esc(p.requirement)}</div>
          <div class="small text-secondary">${DG.esc(p.note)}</div>
        </div>
      </div>
    `).join("");

    panel.innerHTML = `
      <div class="dg-card">
        <div class="dg-card-header flex-wrap">
          <div>
            <h3 class="dg-card-title"><i class="bi bi-search text-primary"></i> Explainable Trust Breakdown: ${DG.esc(a.asset_display_name || a.asset_name)}</h3>
            <div class="dg-card-subtitle">Weighted point contributions and purpose-aware fitness for use</div>
          </div>
          <div class="d-flex align-items-center gap-2">
            ${DG.trustBadge(a.overall_score)}
            <a href="/assets/${a.asset_id}" class="btn btn-sm btn-outline-secondary">Open Asset</a>
          </div>
        </div>

        <div class="row g-2 mb-3 text-center">
          <div class="col-6 col-md-3"><div class="p-2 rounded bg-light border"><div class="small text-muted">Freshness (&times;0.25)</div><div class="fw-bold fs-6">${Number(c.freshness || 0).toFixed(1)} / 25</div></div></div>
          <div class="col-6 col-md-3"><div class="p-2 rounded bg-light border"><div class="small text-muted">Quality (&times;0.35)</div><div class="fw-bold fs-6">${Number(c.quality || 0).toFixed(1)} / 35</div></div></div>
          <div class="col-6 col-md-3"><div class="p-2 rounded bg-light border"><div class="small text-muted">Lineage (&times;0.20)</div><div class="fw-bold fs-6">${Number(c.lineage || 0).toFixed(1)} / 20</div></div></div>
          <div class="col-6 col-md-3"><div class="p-2 rounded bg-light border"><div class="small text-muted">Governance (&times;0.20)</div><div class="fw-bold fs-6">${Number(c.governance || 0).toFixed(1)} / 20</div></div></div>
        </div>

        <div class="row g-3">
          <div class="col-lg-5">
            <h4 class="small fw-bold text-uppercase text-secondary mb-2">Reasons for Score Reductions</h4>
            ${dedHtml}
          </div>
          <div class="col-lg-7">
            <h4 class="small fw-bold text-uppercase text-secondary mb-2">Purpose-Aware Suitability</h4>
            <div class="row g-2">${purpHtml}</div>
          </div>
        </div>
      </div>
    `;
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadTrust();
    document.getElementById("recalcTrustBtn").addEventListener("click", async (e) => {
      e.currentTarget.disabled = true;
      try {
        await DG.api("/api/trust/recalculate", { method: "POST" });
        DG.toast("Recalculated trust scores across all assets.", "success");
        loadTrust();
      } catch (err) {
        DG.toast(err.message, "error");
      } finally {
        e.currentTarget.disabled = false;
      }
    });
  });

  window.dgRefreshPage = loadTrust;
})();
