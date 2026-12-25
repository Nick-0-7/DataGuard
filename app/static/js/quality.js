(function () {
  let qTrendChart, qTypeChart, qFreshnessChart;

  async function loadQuality() {
    try {
      const data = await DG.api("/api/quality/overview");
      const simSel = document.getElementById("simAssetSelect");
      if (simSel && simSel.options.length <= 1) {
        simSel.innerHTML = data.summaries.map((s) =>
          `<option value="${DG.esc(s.asset.name)}" ${s.asset.name === "sales_orders_raw" ? "selected" : ""}>${DG.esc(s.asset.name)}${s.asset.name === "sales_orders_raw" ? " (Demo)" : ""}</option>`
        ).join("");
      }
      renderCharts(data);
      renderMatrix(data.summaries);
      renderRecent(data.recent_results);
      loadSchedule();
    } catch (err) {
      DG.toast(err.message, "error");
    }
  }

  async function loadSchedule() {
    const badge = document.getElementById("schedStatusBadge");
    if (!badge) return;
    try {
      const data = await DG.api("/api/quality/schedule");
      const s = data.schedule;

      if (s.is_running) {
        badge.className = "badge bg-info text-dark";
        badge.textContent = "Running...";
      } else if (s.is_enabled) {
        badge.className = "badge bg-success-subtle text-success border border-success-subtle";
        badge.textContent = data.thread_active ? "Active (Thread)" : "Active (Cron)";
      } else {
        badge.className = "badge bg-secondary-subtle text-secondary border";
        badge.textContent = "Paused";
      }

      const enabledEl = document.getElementById("schedEnabledToggle");
      if (enabledEl) enabledEl.checked = !!s.is_enabled;
      const intervalEl = document.getElementById("schedIntervalSelect");
      if (intervalEl) intervalEl.value = String(s.interval_minutes);
      const incEl = document.getElementById("schedIncidentsToggle");
      if (incEl) incEl.checked = !!s.create_incidents;

      document.getElementById("schedLastRun").textContent = s.last_run_at ? `${DG.fmtDate(s.last_run_at)} (${s.last_run_trigger || "manual"})` : "Never";
      document.getElementById("schedNextRun").textContent = s.next_run_at ? DG.fmtDate(s.next_run_at) : "Not scheduled";
      document.getElementById("schedTotalRuns").textContent = DG.fmtNum(s.total_runs || 0);

      const modeParts = [];
      modeParts.push(data.thread_active ? "In-process loop" : (data.thread_configured ? "Loop starting" : "Thread off"));
      modeParts.push(data.cron_secret_configured ? "Cron secret set" : "Admin-only trigger");
      document.getElementById("schedModeInfo").textContent = modeParts.join(" • ");

      const tbody = document.getElementById("schedHistoryBody");
      const runs = data.recent_runs || [];
      if (!runs.length) {
        tbody.innerHTML = `<tr><td colspan="8" class="text-center py-2 text-muted small">No automated scans executed yet.</td></tr>`;
      } else {
        tbody.innerHTML = runs.slice(0, 6).map((r) => `
          <tr>
            <td class="dg-mono small fw-semibold">${DG.esc(r.run_code)}</td>
            <td class="small text-capitalize">${DG.esc(r.trigger_type)}</td>
            <td class="small text-muted">${DG.fmtDate(r.started_at)}</td>
            <td class="small">${DG.fmtNum(r.assets_checked)}</td>
            <td class="small">${r.checks_failed > 0 ? `<span class="text-danger fw-semibold">${r.checks_failed}</span>` : "0"} / ${r.checks_warning > 0 ? `<span class="text-warning fw-semibold">${r.checks_warning}</span>` : "0"}</td>
            <td class="small">${r.incidents_created}</td>
            <td class="small text-muted">${Number(r.duration_seconds || 0).toFixed(2)}s</td>
            <td>${DG.badge(r.status === "issues_detected" ? "warning" : r.status, r.status.replace(/_/g, " "))}</td>
          </tr>
        `).join("");
      }
    } catch (err) {
      badge.className = "badge bg-danger-subtle text-danger";
      badge.textContent = "Unavailable";
    }
  }

  function renderCharts(data) {
    // Trend
    if (qTrendChart) qTrendChart.destroy();
    qTrendChart = new Chart(document.getElementById("qTrendChart"), {
      type: "line",
      data: {
        labels: data.trend.map((t) => t.label.slice(5)),
        datasets: [{
          label: "Avg Score",
          data: data.trend.map((t) => t.avg_score),
          borderColor: "#06b6d4",
          backgroundColor: "rgba(6, 182, 212, 0.14)",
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

    // Stacked check types
    if (qTypeChart) qTypeChart.destroy();
    const types = ["freshness", "volume", "schema", "missing_values"];
    qTypeChart = new Chart(document.getElementById("qTypeChart"), {
      type: "bar",
      data: {
        labels: ["Freshness", "Volume", "Schema", "Nulls"],
        datasets: [
          { label: "Pass", data: types.map((t) => data.type_counts[t].pass), backgroundColor: "#10b981" },
          { label: "Warning", data: types.map((t) => data.type_counts[t].warning), backgroundColor: "#f59e0b" },
          { label: "Fail", data: types.map((t) => data.type_counts[t].fail), backgroundColor: "#ef4444" },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } },
        plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
      },
    });

    // Freshness SLA
    if (qFreshnessChart) qFreshnessChart.destroy();
    const f = data.freshness_snapshot;
    qFreshnessChart = new Chart(document.getElementById("qFreshnessChart"), {
      type: "bar",
      data: {
        labels: f.map((x) => x.name.replace(/_/g, " ")),
        datasets: [
          {
            label: "SLA (hrs)",
            data: f.map((x) => x.expected_sla_hours),
            backgroundColor: "#cbd5e1",
            borderRadius: 4,
          },
          {
            label: "Hours Since Update",
            data: f.map((x) => x.hours_since_update),
            backgroundColor: f.map((x) => x.status === "fail" ? "#ef4444" : (x.status === "warning" ? "#f59e0b" : "#2563eb")),
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "bottom", labels: { boxWidth: 10 } } },
        scales: { y: { beginAtZero: true }, x: { ticks: { font: { size: 9.5 } } } },
      },
    });
  }

  function _cellBadge(chk) {
    if (!chk) return `<span class="text-muted small">—</span>`;
    return `<div>${DG.badge(chk.status)}<div class="text-muted mt-1" style="font-size:10.5px;">${DG.esc(chk.observed_value)}</div></div>`;
  }

  function renderMatrix(summaries) {
    const tbody = document.getElementById("qualityMatrixBody");
    tbody.innerHTML = summaries.map((s) => `
      <tr>
        <td>
          <a href="/assets/${s.asset.id}" class="fw-bold text-decoration-none text-dark">${DG.esc(s.asset.display_name)}</a>
          <div class="dg-mono text-muted" style="font-size:11px;">${DG.esc(s.asset.name)}</div>
        </td>
        <td>${DG.badge(s.asset.health_status)}</td>
        <td>
          <div class="fw-bold small">${s.asset.quality_score.toFixed(1)}</div>
          <div class="dg-score-bar" style="width:65px;"><div class="dg-score-fill" style="width:${s.asset.quality_score}%;background:${DG.scoreColor(s.asset.quality_score)};"></div></div>
        </td>
        <td>${_cellBadge(s.checks.freshness)}</td>
        <td>${_cellBadge(s.checks.volume)}</td>
        <td>${_cellBadge(s.checks.schema)}</td>
        <td>${_cellBadge(s.checks.missing_values)}</td>
        <td class="text-end">
          <button class="btn btn-sm btn-outline-primary py-0 px-2 run-one-btn" data-id="${s.asset.id}">Run</button>
        </td>
      </tr>
    `).join("");

    tbody.querySelectorAll(".run-one-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          const out = await DG.api(`/api/quality/run/${btn.dataset.id}`, { method: "POST" });
          DG.toast(`Scanned '${out.asset.name}' — score ${out.asset.quality_score.toFixed(1)}.`, "success");
          loadQuality();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  function renderRecent(list) {
    const tbody = document.getElementById("qualityResultsBody");
    tbody.innerHTML = list.slice(0, 20).map((r) => `
      <tr>
        <td class="small text-muted">${DG.fmtDate(r.executed_at)}</td>
        <td class="fw-semibold">${DG.esc(r.asset_name)}</td>
        <td class="text-capitalize">${DG.esc(r.check_type.replace(/_/g, " "))}</td>
        <td class="small">${DG.esc(r.expected_value)}</td>
        <td class="small fw-semibold">${DG.esc(r.observed_value)}</td>
        <td class="small ${Math.abs(r.deviation_pct) >= 20 ? "text-danger fw-bold" : "text-muted"}">${r.deviation_pct ? `${r.deviation_pct > 0 ? "+" : ""}${r.deviation_pct.toFixed(1)}%` : "0.0%"}</td>
        <td class="fw-semibold">${r.score.toFixed(1)}</td>
        <td>${DG.badge(r.status)}</td>
      </tr>
    `).join("");
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadQuality();

    document.getElementById("runAllChecksBtn").addEventListener("click", async (e) => {
      e.target.disabled = true;
      try {
        const res = await DG.api("/api/quality/run", { method: "POST" });
        DG.toast(res.message, "success");
        loadQuality();
      } catch (err) {
        DG.toast(err.message, "error");
      } finally {
        e.target.disabled = false;
      }
    });

    const saveSchedBtn = document.getElementById("saveScheduleBtn");
    if (saveSchedBtn) {
      saveSchedBtn.addEventListener("click", async () => {
        saveSchedBtn.disabled = true;
        try {
          const out = await DG.api("/api/quality/schedule", {
            method: "PUT",
            body: JSON.stringify({
              is_enabled: document.getElementById("schedEnabledToggle").checked,
              interval_minutes: Number(document.getElementById("schedIntervalSelect").value),
              create_incidents: document.getElementById("schedIncidentsToggle").checked,
            }),
          });
          DG.toast(out.message || "Schedule updated.", "success");
          loadSchedule();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          saveSchedBtn.disabled = false;
        }
      });
    }

    const triggerCronBtn = document.getElementById("triggerCronScanBtn");
    if (triggerCronBtn) {
      triggerCronBtn.addEventListener("click", async () => {
        triggerCronBtn.disabled = true;
        try {
          const out = await DG.api("/api/quality/cron/run", {
            method: "POST",
            body: JSON.stringify({ enforce_due: false }),
          });
          const msg = (out.run && out.run.summary) || out.reason || "Scheduled scan completed.";
          DG.toast(msg, out.status === "issues_detected" ? "warning" : "success", 5000);
          loadQuality();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          triggerCronBtn.disabled = false;
        }
      });
    }

    document.querySelectorAll("[data-sim-type]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const anomalyType = btn.dataset.simType;
        const assetName = document.getElementById("simAssetSelect").value;
        const banner = document.getElementById("simResultBanner");
        btn.disabled = true;
        try {
          const out = await DG.api("/api/simulation/inject", {
            method: "POST",
            body: JSON.stringify({
              asset_name: assetName,
              anomaly_type: anomalyType,
              params: anomalyType === "volume_drop" && assetName === "sales_orders_raw" ? { target_count: 2000 } : {},
            }),
          });
          const created = out.quality_scan.incidents_created || [];
          const impacted = out.downstream_impact.affected_assets || [];
          banner.classList.remove("d-none");
          banner.innerHTML = `
            <div class="alert alert-warning mb-0 d-flex flex-wrap justify-content-between align-items-center gap-2">
              <div class="small">
                <strong><i class="bi bi-lightning-charge-fill me-1"></i>Simulation Executed:</strong> ${DG.esc(out.simulation.summary)}
                <br>Downstream assets exposed: <strong>${impacted.length}</strong> (${DG.esc(impacted.map((i) => i.name).join(", ") || "none")}).
                ${created.length ? `Raised <strong>${DG.esc(created[0].incident_code)}</strong> with probable RCA &amp; pending governance finding.` : ""}
              </div>
              <div class="d-flex gap-2">
                ${created.length ? `<a href="/incidents/${created[0].id}" class="btn btn-sm btn-danger">Investigate Incident</a>` : ""}
                <a href="/lineage?focus=${out.quality_scan.asset.id}" class="btn btn-sm btn-outline-dark">View Lineage Impact</a>
                <a href="/governance" class="btn btn-sm btn-outline-primary">Governance Review</a>
              </div>
            </div>
          `;
          DG.toast(out.simulation.summary, "warning", 5500);
          loadQuality();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          btn.disabled = false;
        }
      });
    });
  });

  window.dgRefreshPage = loadQuality;
})();
