(function () {
  let qualityChart, donutChart, volumeChart;

  async function loadDashboard() {
    try {
      const data = await DG.api("/api/dashboard");
      const s = data.summary;

      document.getElementById("kpiTotal").textContent = DG.fmtNum(s.total_datasets);
      document.getElementById("kpiHealthy").textContent = DG.fmtNum(s.healthy_datasets);
      document.getElementById("kpiWarning").textContent = DG.fmtNum(s.warning_datasets);
      document.getElementById("kpiCritical").textContent = DG.fmtNum(s.critical_datasets);
      document.getElementById("kpiIncidents").textContent = DG.fmtNum(s.active_incidents);
      document.getElementById("kpiPendingMeta").textContent = `${s.pending_findings} pending review(s)`;
      const trustEl = document.getElementById("kpiTrust");
      trustEl.textContent = s.overall_trust_score.toFixed(1);
      trustEl.style.color = DG.scoreColor(s.overall_trust_score);
      document.getElementById("kpiTrustTier").textContent =
        s.overall_trust_score >= 80 ? "High Trust" : (s.overall_trust_score >= 60 ? "Moderate Trust" : "Low Trust");

      renderCharts(data);
      renderIncidents(data.recent_incidents);
      renderAlerts(data.recent_alerts);
      renderPipelines(data.recent_pipelines);
      renderActivity(data.recent_activity);
    } catch (err) {
      DG.toast(err.message, "error");
    }
  }

  function renderCharts(data) {
    // 1. Quality Trend Line Chart
    const qCtx = document.getElementById("qualityTrendChart");
    if (qualityChart) qualityChart.destroy();
    const qLabels = data.quality_trend.map((d) => d.date.slice(5));
    const qVals = data.quality_trend.map((d) => d.avg_score);
    qualityChart = new Chart(qCtx, {
      type: "line",
      data: {
        labels: qLabels.length ? qLabels : ["Today"],
        datasets: [{
          label: "Avg Quality Score",
          data: qVals.length ? qVals : [data.summary.avg_quality_score],
          borderColor: "#2563eb",
          backgroundColor: "rgba(37, 99, 235, 0.12)",
          borderWidth: 2.5,
          fill: true,
          tension: 0.35,
          pointRadius: 4,
          pointBackgroundColor: "#06b6d4",
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: { min: 0, max: 100, grid: { color: "#f1f5f9" } },
          x: { grid: { display: false } },
        },
      },
    });

    // 2. Health Distribution Donut
    const dCtx = document.getElementById("healthDonutChart");
    if (donutChart) donutChart.destroy();
    const hd = data.health_distribution;
    donutChart = new Chart(dCtx, {
      type: "doughnut",
      data: {
        labels: ["Healthy", "Warning", "Critical"],
        datasets: [{
          data: [hd.healthy, hd.warning, hd.critical],
          backgroundColor: ["#10b981", "#f59e0b", "#ef4444"],
          borderWidth: 2,
          borderColor: "#fff",
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "66%",
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 10, padding: 12 } },
        },
      },
    });

    // 3. Volume vs Baseline Bar Chart
    const vCtx = document.getElementById("volumeBarChart");
    if (volumeChart) volumeChart.destroy();
    const vc = data.volume_comparison.slice(0, 6);
    volumeChart = new Chart(vCtx, {
      type: "bar",
      data: {
        labels: vc.map((x) => x.name.replace(/_/g, " ")),
        datasets: [
          {
            label: "Baseline",
            data: vc.map((x) => x.baseline),
            backgroundColor: "#cbd5e1",
            borderRadius: 4,
          },
          {
            label: "Current",
            data: vc.map((x) => x.current),
            backgroundColor: vc.map((x) =>
              x.health_status === "critical" ? "#ef4444" : (x.health_status === "warning" ? "#f59e0b" : "#06b6d4")
            ),
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
        scales: {
          y: { beginAtZero: true, grid: { color: "#f1f5f9" } },
          x: { grid: { display: false }, ticks: { maxRotation: 25, font: { size: 10 } } },
        },
      },
    });
  }

  function renderIncidents(list) {
    const tbody = document.getElementById("recentIncidentsBody");
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="dg-empty py-4"><i class="bi bi-shield-check text-success"></i>All datasets healthy — no active incidents. Use <strong>Simulate -80% Drop</strong> in the top bar to run the live demo.</td></tr>`;
      return;
    }
    tbody.innerHTML = list.map((inc) => `
      <tr>
        <td class="dg-mono fw-semibold text-primary">${DG.esc(inc.incident_code)}</td>
        <td><a href="/assets/${inc.asset_id}" class="fw-semibold text-decoration-none text-dark">${DG.esc(inc.asset_name)}</a></td>
        <td>${DG.esc(inc.issue_type.replace(/_/g, " "))}</td>
        <td>${DG.badge(inc.severity)}</td>
        <td class="text-muted small">${DG.fmtDate(inc.detected_at)}</td>
        <td>${DG.badge(inc.status)}</td>
        <td>${DG.badge(inc.governance_decision)}</td>
        <td class="text-end"><a href="/incidents/${inc.id}" class="btn btn-sm btn-outline-primary py-0 px-2">View Details</a></td>
      </tr>
    `).join("");
  }

  function renderAlerts(list) {
    const el = document.getElementById("recentAlertsList");
    if (!list.length) {
      el.innerHTML = `<div class="dg-empty py-3"><i class="bi bi-check2-circle text-success"></i>No recent quality alerts.</div>`;
      return;
    }
    el.innerHTML = list.map((a) => `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2 border-bottom">
        <div>
          <div class="fw-semibold small">${DG.esc(a.asset_name)} &bull; ${DG.esc(a.check_type.replace(/_/g, " "))}</div>
          <div class="text-muted" style="font-size:11.5px;">Observed ${DG.esc(a.observed_value)} (exp. ${DG.esc(a.expected_value)})</div>
        </div>
        ${DG.badge(a.status)}
      </div>
    `).join("");
  }

  function renderPipelines(list) {
    const el = document.getElementById("recentPipelinesList");
    if (!list.length) {
      el.innerHTML = `<div class="dg-empty py-3"><i class="bi bi-cpu"></i>No pipeline runs logged.</div>`;
      return;
    }
    el.innerHTML = list.map((p) => `
      <div class="d-flex align-items-start justify-content-between gap-2 py-2 border-bottom">
        <div class="text-truncate">
          <div class="fw-semibold small text-truncate">${DG.esc(p.pipeline_name)}</div>
          <div class="text-muted" style="font-size:11.5px;">${DG.fmtNum(p.records_processed)} / ${DG.fmtNum(p.records_expected)} rows &bull; ${DG.fmtDate(p.started_at)}</div>
        </div>
        ${DG.badge(p.status)}
      </div>
    `).join("");
  }

  function renderActivity(list) {
    const el = document.getElementById("recentActivityList");
    if (!list.length) {
      el.innerHTML = `<div class="dg-empty py-3"><i class="bi bi-clock"></i>No activity yet.</div>`;
      return;
    }
    el.innerHTML = list.slice(0, 6).map((a) => `
      <div class="py-2 border-bottom small">
        <div class="text-dark">${DG.esc(a.description)}</div>
        <div class="text-muted" style="font-size:11px;">${DG.esc(a.actor_name)} &bull; ${DG.fmtDate(a.created_at)}</div>
      </div>
    `).join("");
  }

  window.dgRefreshPage = loadDashboard;
  document.addEventListener("DOMContentLoaded", loadDashboard);
})();
