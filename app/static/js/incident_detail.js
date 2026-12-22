(function () {
  const container = document.getElementById("incidentDetailContainer");
  const incidentId = Number(container.dataset.incidentId);
  let miniCy = null;

  async function loadDetail() {
    try {
      const data = await DG.api(`/api/incidents/${incidentId}`);
      const inc = data.incident;
      const impact = data.downstream_impact;
      const evidence = inc.evidence || [];
      const steps = inc.recommended_steps || [];
      const reviews = inc.governance_reviews || [];

      const evHtml = evidence.length
        ? evidence.map((e) => `
          <div class="dg-evidence-item rank-${e.rank_order}">
            <div class="d-flex justify-content-between align-items-center mb-1">
              <div class="fw-bold small">#${e.rank_order} &bull; ${DG.esc(e.title)}</div>
              <span class="badge text-bg-light border">Weight ${e.weight_score.toFixed(0)}</span>
            </div>
            <div class="small text-secondary">${DG.esc(e.summary)}</div>
            <div class="text-muted mt-1" style="font-size:11px;">Type: ${DG.esc(e.evidence_type.replace(/_/g, " "))}${e.source_asset_name ? ` &bull; Source: ${DG.esc(e.source_asset_name)}` : ""}</div>
          </div>
        `).join("")
        : `<div class="small text-muted">No supporting evidence recorded yet. Click "Re-run Root Cause Rules".</div>`;

      const impactRows = (impact.affected_assets || []).length
        ? impact.affected_assets.map((d) => `
          <tr>
            <td>
              <a href="/assets/${d.asset_id}" class="fw-semibold text-decoration-none text-dark">${DG.esc(d.display_name)}</a>
              ${d.is_report ? '<span class="dg-badge dg-badge-report ms-1" style="font-size:9.5px;">Report</span>' : ''}
            </td>
            <td class="small">${DG.esc(d.owner_name)}</td>
            <td class="dg-mono small text-secondary">${DG.esc(d.path_display)}</td>
            <td>${DG.badge(d.health_status)}</td>
            <td class="small">${DG.esc(d.business_impact)}</td>
          </tr>
        `).join("")
        : `<tr><td colspan="5" class="text-center py-3 text-muted">No downstream assets depend on this dataset.</td></tr>`;

      const govHtml = reviews.length
        ? reviews.map((r) => `
          <div class="p-3 rounded-3 bg-light border small d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
            <div>
              <div class="fw-bold">${DG.esc(r.finding_code)} &bull; ${DG.badge(r.decision)}</div>
              <div class="text-muted mt-1">${DG.esc(r.suggested_action)}</div>
              ${r.notes ? `<div class="mt-1 text-dark"><strong>Reviewer Notes:</strong> ${DG.esc(r.notes)} (${DG.esc(r.reviewer_name || "Admin")})</div>` : ""}
            </div>
            <a href="/governance" class="btn btn-sm btn-dg-primary">Open Governance Review</a>
          </div>
        `).join("")
        : `<div class="small text-muted">No governance finding linked.</div>`;

      container.innerHTML = `
        <div class="dg-card mb-3">
          <div class="d-flex flex-wrap justify-content-between align-items-start gap-3">
            <div>
              <div class="d-flex align-items-center gap-2 mb-1">
                <span class="dg-mono badge text-bg-light border">${DG.esc(inc.incident_code)}</span>
                ${DG.badge(inc.severity)}
                ${DG.badge(inc.status)}
                ${DG.badge(inc.governance_decision)}
              </div>
              <h2 class="h4 fw-bold mb-1">${DG.esc(inc.title)}</h2>
              <p class="text-secondary small mb-2">${DG.esc(inc.description)}</p>
              <div class="small text-muted">
                Dataset: <a href="/assets/${inc.asset_id}" class="fw-semibold text-decoration-none">${DG.esc(inc.asset_name)}</a>
                &bull; Issue: <span class="text-capitalize">${DG.esc(inc.issue_type.replace(/_/g, " "))}</span>
                &bull; Detected: ${DG.fmtDate(inc.detected_at)}
              </div>
            </div>
            <div class="text-center p-3 rounded-3 border" style="background:#f8fbff;min-width:165px;">
              <div class="small text-muted fw-semibold">RCA CONFIDENCE</div>
              <div class="h3 fw-bold mb-0" style="color:${inc.confidence_level === 'high' ? '#10b981' : (inc.confidence_level === 'medium' ? '#f59e0b' : '#64748b')};">${inc.confidence_score.toFixed(0)}%</div>
              <div class="small text-uppercase fw-semibold text-secondary">${DG.esc(inc.confidence_level)} confidence</div>
            </div>
          </div>
        </div>

        <div class="row g-3 mb-3">
          <div class="col-lg-6">
            <div class="dg-card h-100">
              <div class="dg-card-header">
                <h3 class="dg-card-title"><i class="bi bi-lightbulb-fill text-warning"></i> Probable Root Cause (Rule-Based)</h3>
              </div>
              <div class="p-3 rounded-3 border-start border-4 border-primary bg-light mb-3 small">
                <div class="fw-semibold text-dark">${DG.esc(inc.probable_root_cause || "Pending analysis.")}</div>
                <div class="text-muted mt-2" style="font-size:11px;">
                  <i class="bi bi-info-circle me-1"></i>Note: Causes are ranked using transparent rules over check history, pipeline events, and lineage. Verify logs before confirming.
                </div>
              </div>
              <h4 class="small fw-bold text-uppercase text-secondary mb-2">Supporting Ranked Evidence</h4>
              ${evHtml}
            </div>
          </div>

          <div class="col-lg-6">
            <div class="dg-card h-100">
              <div class="dg-card-header">
                <h3 class="dg-card-title"><i class="bi bi-diagram-3-fill text-danger"></i> Impacted Lineage Subgraph</h3>
                <a href="/lineage?focus=${inc.asset_id}" class="btn btn-sm btn-outline-info py-0 px-2">Full Explorer</a>
              </div>
              <div class="dg-cy-mini mb-3" id="incidentMiniCy"></div>
              <h4 class="small fw-bold text-uppercase text-secondary mb-2">Recommended Investigation Steps</h4>
              <ol class="small text-secondary ps-3 mb-0">
                ${steps.map((s) => `<li class="mb-1">${DG.esc(s)}</li>`).join("")}
              </ol>
            </div>
          </div>
        </div>

        <div class="dg-card mb-3">
          <div class="dg-card-header">
            <h3 class="dg-card-title"><i class="bi bi-bullseye text-danger"></i> Downstream Impact Analysis (${impact.total_affected} assets, ${impact.total_reports_affected} business report(s))</h3>
          </div>
          <div class="table-responsive">
            <table class="dg-table">
              <thead><tr><th>Impacted Asset</th><th>Owner</th><th>Dependency Path</th><th>Health</th><th>Potential Business Impact</th></tr></thead>
              <tbody>${impactRows}</tbody>
            </table>
          </div>
        </div>

        <div class="dg-card">
          <div class="dg-card-header">
            <h3 class="dg-card-title"><i class="bi bi-clipboard2-check text-primary"></i> Linked Governance Review</h3>
          </div>
          ${govHtml}
        </div>
      `;

      renderMiniGraph(data.lineage_graph.elements);
    } catch (err) {
      container.innerHTML = `<div class="alert alert-danger">${DG.esc(err.message)}</div>`;
    }
  }

  function renderMiniGraph(elements) {
    const el = document.getElementById("incidentMiniCy");
    if (!el || typeof cytoscape === "undefined") return;
    if (miniCy) miniCy.destroy();

    const layers = {};
    elements.filter((e) => !e.data.source).forEach((n) => {
      const l = n.data.layer || 0;
      (layers[l] = layers[l] || []).push(n.data.id);
    });

    miniCy = cytoscape({
      container: el,
      elements,
      style: [
        {
          selector: "node",
          style: {
            shape: "round-rectangle",
            width: 140,
            height: 44,
            "background-color": "#fff",
            "border-width": 2.5,
            "border-color": "#10b981",
            label: "data(label)",
            "font-size": 10,
            "font-weight": 600,
            "text-valign": "center",
            "text-halign": "center",
            color: "#0f172a",
            "text-wrap": "wrap",
            "text-max-width": "126px",
          },
        },
        { selector: 'node[health_status="critical"]', style: { "border-color": "#ef4444", "background-color": "#fef2f2" } },
        { selector: 'node[highlighted="origin"]', style: { "border-color": "#dc2626", "border-width": 4, "background-color": "#fee2e2" } },
        { selector: 'node[highlighted="impacted"]', style: { "border-color": "#ea580c", "border-width": 3.5, "background-color": "#fff7ed" } },
        { selector: "edge", style: { width: 2, "line-color": "#94a3b8", "target-arrow-color": "#94a3b8", "target-arrow-shape": "triangle", "curve-style": "bezier" } },
        { selector: "edge[?highlighted]", style: { width: 3.5, "line-color": "#ef4444", "target-arrow-color": "#ef4444" } },
      ],
      layout: {
        name: "preset",
        positions: (node) => {
          const l = node.data("layer") || 0;
          const sib = layers[l] || [node.id()];
          const idx = sib.indexOf(node.id());
          return { x: 90 + l * 180, y: 155 + (idx - (sib.length - 1) / 2) * 85 };
        },
      },
    });
    miniCy.fit(undefined, 24);
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadDetail();
    const rerun = document.getElementById("rerunRcaBtn");
    if (rerun) {
      rerun.addEventListener("click", async () => {
        rerun.disabled = true;
        try {
          await DG.api(`/api/incidents/${incidentId}/analyze`, { method: "POST" });
          DG.toast("Re-ran evidence-based root cause analysis.", "success");
          loadDetail();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          rerun.disabled = false;
        }
      });
    }
    const resolve = document.getElementById("markResolvedBtn");
    if (resolve) {
      resolve.addEventListener("click", async () => {
        resolve.disabled = true;
        try {
          await DG.api(`/api/incidents/${incidentId}/status`, {
            method: "PATCH",
            body: JSON.stringify({ status: "resolved" }),
          });
          DG.toast("Incident marked as resolved and trust scores recalculated.", "success");
          loadDetail();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          resolve.disabled = false;
        }
      });
    }
  });

  window.dgRefreshPage = loadDetail;
})();
