(function () {
  async function loadIncidents() {
    const severity = document.getElementById("incSeverityFilter").value;
    const status = document.getElementById("incStatusFilter").value;
    const params = new URLSearchParams();
    if (severity) params.set("severity", severity);
    if (status) params.set("status", status);

    try {
      const data = await DG.api(`/api/incidents?${params.toString()}`);
      const c = data.counts;
      document.getElementById("incTotal").textContent = DG.fmtNum(c.total);
      document.getElementById("incOpen").textContent = DG.fmtNum(c.open);
      document.getElementById("incInvestigating").textContent = DG.fmtNum(c.investigating);
      document.getElementById("incCritical").textContent = DG.fmtNum(c.critical);

      const tbody = document.getElementById("incidentsTableBody");
      if (!data.incidents.length) {
        tbody.innerHTML = `<tr><td colspan="9" class="dg-empty py-4"><i class="bi bi-shield-check text-success"></i>No incidents match these filters. Run an anomaly simulation from <strong>Quality &amp; Simulation</strong> or the top bar.</td></tr>`;
        return;
      }
      tbody.innerHTML = data.incidents.map((inc) => `
        <tr>
          <td class="dg-mono fw-semibold text-primary">${DG.esc(inc.incident_code)}</td>
          <td><a href="/assets/${inc.asset_id}" class="fw-semibold text-decoration-none text-dark">${DG.esc(inc.asset_name)}</a></td>
          <td>
            <div class="fw-semibold small">${DG.esc(inc.title)}</div>
            <div class="text-muted text-capitalize" style="font-size:11px;">${DG.esc(inc.issue_type.replace(/_/g, " "))}</div>
          </td>
          <td>${DG.badge(inc.severity)}</td>
          <td><span class="badge text-bg-light border">${DG.esc(inc.confidence_level)} (${inc.confidence_score.toFixed(0)}%)</span></td>
          <td class="small text-muted">${DG.fmtDate(inc.detected_at)}</td>
          <td>${DG.badge(inc.status)}</td>
          <td>${DG.badge(inc.governance_decision)}</td>
          <td class="text-end"><a href="/incidents/${inc.id}" class="btn btn-sm btn-outline-primary py-0 px-2">Investigate</a></td>
        </tr>
      `).join("");
    } catch (err) {
      DG.toast(err.message, "error");
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadIncidents();
    document.getElementById("incSeverityFilter").addEventListener("change", loadIncidents);
    document.getElementById("incStatusFilter").addEventListener("change", loadIncidents);
  });

  window.dgRefreshPage = loadIncidents;
})();
