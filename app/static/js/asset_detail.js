(function () {
  const container = document.getElementById("assetDetailContainer");
  const assetId = Number(container.dataset.assetId);

  async function loadAssetDetail() {
    try {
      const data = await DG.api(`/api/assets/${assetId}`);
      const a = data.asset;
      const t = data.trust || {};
      const cols = a.columns || [];

      const colRows = cols.length
        ? cols.map((c) => `
          <tr>
            <td class="dg-mono fw-semibold">${DG.esc(c.column_name)} ${c.is_expected ? "" : `<span class="dg-badge dg-badge-warning ms-1">New</span>`}</td>
            <td><span class="badge text-bg-light border">${DG.esc(c.data_type)}</span></td>
            <td class="text-end">${DG.fmtNum(c.distinct_count)}</td>
            <td>
              <div class="d-flex align-items-center gap-2">
                <div class="dg-score-bar flex-grow-1" style="max-width:90px;">
                  <div class="dg-score-fill" style="width:${Math.min(100, c.null_percentage)}%;background:${c.null_percentage > 15 ? "#ef4444" : (c.null_percentage > 5 ? "#f59e0b" : "#10b981")};"></div>
                </div>
                <span class="small">${c.null_percentage.toFixed(1)}% (${DG.fmtNum(c.null_count)})</span>
              </div>
            </td>
            <td class="small text-muted">${DG.esc((c.sample_values || []).slice(0, 3).join(", "))}</td>
          </tr>
        `).join("")
        : `<tr><td colspan="5" class="text-center py-3 text-muted">No profiled columns yet. Upload a CSV to profile this dataset.</td></tr>`;

      const upHtml = data.upstream.length
        ? data.upstream.map((u) => `<a href="/assets/${u.asset.id}" class="d-flex justify-content-between align-items-center py-2 border-bottom text-decoration-none text-dark"><span class="fw-semibold small">${DG.esc(u.asset.name)}</span>${DG.badge(u.asset.health_status)}</a>`).join("")
        : `<div class="small text-muted py-2">Root source dataset (no upstream dependencies).</div>`;

      const downHtml = (data.downstream.affected_assets || []).length
        ? data.downstream.affected_assets.map((d) => `<a href="/assets/${d.asset_id}" class="d-flex justify-content-between align-items-center py-2 border-bottom text-decoration-none text-dark"><span class="fw-semibold small">${DG.esc(d.name)} ${d.is_report ? '<span class="dg-badge dg-badge-report ms-1" style="font-size:9px;">Report</span>' : ''}</span>${DG.badge(d.health_status)}</a>`).join("")
        : `<div class="small text-muted py-2">Terminal dataset (no downstream consumers).</div>`;

      let previewHtml = `<div class="small text-muted">No CSV preview rows available.</div>`;
      if (data.preview_rows && data.preview_rows.length) {
        const headers = Object.keys(data.preview_rows[0]);
        previewHtml = `<div class="table-responsive"><table class="dg-table"><thead><tr>${headers.map((h) => `<th>${DG.esc(h)}</th>`).join("")}</tr></thead><tbody>` +
          data.preview_rows.map((r) => `<tr>${headers.map((h) => `<td class="small">${DG.esc(r[h])}</td>`).join("")}</tr>`).join("") +
          `</tbody></table></div>`;
      }

      const resRows = (data.quality_results || []).slice(0, 12).map((r) => `
        <tr>
          <td class="small text-muted">${DG.fmtDate(r.executed_at)}</td>
          <td class="fw-semibold text-capitalize">${DG.esc(r.check_type.replace(/_/g, " "))}</td>
          <td class="small">${DG.esc(r.expected_value)}</td>
          <td class="small fw-semibold">${DG.esc(r.observed_value)}</td>
          <td>${r.score.toFixed(1)}</td>
          <td>${DG.badge(r.status)}</td>
        </tr>
      `).join("");

      container.innerHTML = `
        <div class="dg-card mb-3">
          <div class="d-flex flex-wrap justify-content-between align-items-start gap-3">
            <div>
              <div class="d-flex align-items-center gap-2 mb-1">
                <span class="dg-mono badge text-bg-light border">${DG.esc(a.asset_code)}</span>
                ${DG.badge(a.health_status)}
                ${a.is_report ? '<span class="dg-badge dg-badge-report">Business Report</span>' : ''}
              </div>
              <h2 class="h4 fw-bold mb-1">${DG.esc(a.display_name)} <span class="dg-mono text-muted fs-6">(${DG.esc(a.name)})</span></h2>
              <p class="text-muted small mb-2">${DG.esc(a.description || "No description provided.")}</p>
              <div class="d-flex flex-wrap gap-3 small text-secondary">
                <span><i class="bi bi-folder2 me-1"></i>${DG.esc(a.business_domain)}</span>
                <span><i class="bi bi-person me-1"></i>${DG.esc(a.owner_name)} (${DG.esc(a.owner_email)})</span>
                <span><i class="bi bi-hdd me-1"></i>${DG.esc(a.source_type)}</span>
                <span class="dg-mono"><i class="bi bi-link-45deg me-1"></i>${DG.esc(a.storage_location)}</span>
              </div>
            </div>
            <div class="d-flex gap-3 text-center">
              <div class="p-2 px-3 rounded-3 bg-light border">
                <div class="small text-muted">Records</div>
                <div class="fw-bold fs-5">${DG.fmtNum(a.current_record_count)}</div>
                <div style="font-size:10.5px;" class="text-muted">base: ${DG.fmtNum(a.baseline_record_count)}</div>
              </div>
              <div class="p-2 px-3 rounded-3 bg-light border">
                <div class="small text-muted">Quality</div>
                <div class="fw-bold fs-5" style="color:${DG.scoreColor(a.quality_score)};">${a.quality_score.toFixed(1)}</div>
                <div style="font-size:10.5px;" class="text-muted">SLA: ${a.expected_freshness_hours}h</div>
              </div>
              <div class="p-2 px-3 rounded-3 bg-light border">
                <div class="small text-muted">Trust</div>
                <div class="fw-bold fs-5" style="color:${DG.scoreColor(t.overall_score || a.trust_score)};">${(t.overall_score || a.trust_score).toFixed(1)}</div>
                <div style="font-size:10.5px;" class="text-muted text-uppercase">${DG.esc(t.trust_tier || "high")}</div>
              </div>
            </div>
          </div>
        </div>

        <div class="row g-3 mb-3">
          <div class="col-lg-8">
            <div class="dg-card h-100">
              <div class="dg-card-header">
                <h3 class="dg-card-title"><i class="bi bi-table text-primary"></i> Schema &amp; Column Profile (${cols.length} columns)</h3>
              </div>
              <div class="table-responsive">
                <table class="dg-table">
                  <thead><tr><th>Column</th><th>Type</th><th class="text-end">Distinct</th><th>Missing Values</th><th>Sample Values</th></tr></thead>
                  <tbody>${colRows}</tbody>
                </table>
              </div>
            </div>
          </div>
          <div class="col-lg-4">
            <div class="dg-card mb-3">
              <h3 class="dg-card-title mb-2"><i class="bi bi-arrow-down-left-square text-info"></i> Upstream Sources</h3>
              ${upHtml}
            </div>
            <div class="dg-card">
              <h3 class="dg-card-title mb-2"><i class="bi bi-arrow-up-right-square text-warning"></i> Downstream Impact</h3>
              ${downHtml}
            </div>
          </div>
        </div>

        <div class="dg-card mb-3">
          <div class="dg-card-header">
            <h3 class="dg-card-title"><i class="bi bi-clipboard-data text-primary"></i> Recent Quality Check Executions</h3>
          </div>
          <div class="table-responsive">
            <table class="dg-table">
              <thead><tr><th>Timestamp</th><th>Check</th><th>Expected</th><th>Observed</th><th>Score</th><th>Status</th></tr></thead>
              <tbody>${resRows}</tbody>
            </table>
          </div>
        </div>

        <div class="dg-card">
          <div class="dg-card-header">
            <h3 class="dg-card-title"><i class="bi bi-eye text-secondary"></i> Sample Data Preview (Top 10 Rows)</h3>
          </div>
          ${previewHtml}
        </div>
      `;
    } catch (err) {
      container.innerHTML = `<div class="alert alert-danger">${DG.esc(err.message)}</div>`;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadAssetDetail();
    const scanBtn = document.getElementById("runSingleScanBtn");
    if (scanBtn) {
      scanBtn.addEventListener("click", async () => {
        scanBtn.disabled = true;
        try {
          const out = await DG.api(`/api/quality/run/${assetId}`, { method: "POST" });
          DG.toast(
            `Checks completed. Health: ${out.asset.health_status.toUpperCase()}, Quality: ${out.asset.quality_score.toFixed(1)}.`,
            out.asset.health_status === "critical" ? "warning" : "success"
          );
          loadAssetDetail();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          scanBtn.disabled = false;
        }
      });
    }
  });

  window.dgRefreshPage = loadAssetDetail;
})();
