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
      const aiSummary = data.ai_summary || null;
      const aiStatus = data.ai_status || { configured: false, active_provider: "rule_engine" };

      const evHtml = evidence.length
        ? evidence.map((e) => {
          const cid = e.citation_id || `EV-${e.rank_order}`;
          return `
          <div class="dg-evidence-item rank-${e.rank_order}" id="evidence_${DG.esc(cid)}" style="transition:box-shadow 0.25s ease,border-color 0.25s ease;">
            <div class="d-flex justify-content-between align-items-center mb-1 gap-2">
              <div class="fw-bold small d-flex align-items-center gap-2">
                <span class="dg-mono badge text-bg-dark">${DG.esc(cid)}</span>
                <span>#${e.rank_order} &bull; ${DG.esc(e.title)}</span>
              </div>
              <span class="badge text-bg-light border">Weight ${e.weight_score.toFixed(0)}</span>
            </div>
            <div class="small text-secondary">${DG.esc(e.summary)}</div>
            <div class="text-muted mt-1" style="font-size:11px;">Type: ${DG.esc(e.evidence_type.replace(/_/g, " "))}${e.source_asset_name ? ` &bull; Source: ${DG.esc(e.source_asset_name)}` : ""}</div>
          </div>
        `;
        }).join("")
        : `<div class="small text-muted">No supporting evidence recorded yet. Click "Re-run Root Cause Rules".</div>`;

      const aiCardHtml = buildAiSummaryCard(aiSummary, aiStatus);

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

        <div class="dg-card mb-3" id="aiSummaryCard">
          ${aiCardHtml}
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
      bindAiSummaryHandlers();
    } catch (err) {
      container.innerHTML = `<div class="alert alert-danger">${DG.esc(err.message)}</div>`;
    }
  }

  function renderCitationBadges(ids) {
    if (!ids || !ids.length) return `<span class="text-muted small">None</span>`;
    return ids.map((cid) =>
      `<button type="button" class="btn btn-sm py-0 px-2 dg-mono border bg-white text-primary ev-jump-btn" style="font-size:11px;" data-cid="${DG.esc(cid)}" title="Jump to ${DG.esc(cid)}">${DG.esc(cid)}</button>`
    ).join(" ");
  }

  function buildAiSummaryCard(aiSummary, aiStatus) {
    const providerLabel = aiStatus.configured
      ? `${String(aiStatus.active_provider || "").toUpperCase()} (${aiStatus.active_model || "default"})`
      : "Deterministic Rule Fallback";

    const header = `
      <div class="dg-card-header flex-wrap gap-2">
        <div>
          <h3 class="dg-card-title"><i class="bi bi-stars text-primary"></i> AI-Assisted RCA Summary <span class="badge text-bg-light border fw-normal ms-1" style="font-size:10.5px;">Guardrailed</span></h3>
          <div class="dg-card-subtitle">Grounded strictly in ranked rule-based evidence IDs &bull; Provider: <strong>${DG.esc(providerLabel)}</strong></div>
        </div>
        <div class="d-flex gap-2 flex-wrap">
          ${aiStatus.configured ? `<button class="btn btn-sm btn-outline-secondary" id="genAiDetBtn"><i class="bi bi-diagram-2 me-1"></i>Rule-Only Summary</button>` : ""}
          <button class="btn btn-sm btn-dg-primary" id="genAiSummaryBtn">
            <i class="bi bi-magic me-1"></i>${aiSummary ? "Regenerate Summary" : "Generate Summary"}
          </button>
        </div>
      </div>
    `;

    if (!aiSummary) {
      return `${header}
        <div class="p-3 rounded-3 bg-light border small text-secondary d-flex align-items-center gap-2">
          <i class="bi bi-shield-lock text-primary fs-5"></i>
          <div>
            No executive summary generated yet. Click <strong>Generate Summary</strong> to synthesize an evidence-cited briefing
            ${aiStatus.configured ? "using the configured LLM with strict citation verification and automatic deterministic fallback." : "using DataGuard's deterministic rule-based evidence summary (no LLM API key configured)."}
          </div>
        </div>
      `;
    }

    const isLlm = aiSummary.generation_mode === "llm";
    const modeBadge = isLlm
      ? `<span class="badge bg-primary-subtle text-primary border border-primary-subtle"><i class="bi bi-stars me-1"></i>LLM: ${DG.esc(aiSummary.provider)}${aiSummary.model_name ? ` / ${DG.esc(aiSummary.model_name)}` : ""}</span>`
      : `<span class="badge bg-secondary-subtle text-dark border"><i class="bi bi-cpu me-1"></i>Deterministic Fallback</span>`;

    const strippedBadge = aiSummary.invalid_citations_stripped > 0
      ? `<span class="badge bg-warning-subtle text-dark border border-warning-subtle"><i class="bi bi-funnel me-1"></i>${aiSummary.invalid_citations_stripped} ungrounded citation(s) stripped</span>`
      : "";

    const findingsHtml = (aiSummary.key_findings || []).length
      ? aiSummary.key_findings.map((f) => `
          <li class="mb-2">
            <span class="text-dark">${DG.esc(f.statement)}</span>
            <span class="ms-1 d-inline-flex gap-1 align-items-center">${renderCitationBadges(f.evidence_ids)}</span>
          </li>
        `).join("")
      : "";

    const checksHtml = (aiSummary.recommended_next_checks || []).length
      ? `<ul class="small text-secondary ps-3 mb-0">${aiSummary.recommended_next_checks.map((c) => `<li class="mb-1">${DG.esc(c)}</li>`).join("")}</ul>`
      : "";

    return `${header}
      <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
        ${modeBadge}
        ${strippedBadge}
        <span class="small text-muted">Generated ${DG.fmtDate(aiSummary.created_at)} by ${DG.esc(aiSummary.generated_by_name)}</span>
      </div>
      ${aiSummary.fallback_reason ? `<div class="alert alert-light border py-2 px-3 small text-muted mb-2"><i class="bi bi-info-circle me-1"></i>${DG.esc(aiSummary.fallback_reason)}</div>` : ""}
      <div class="p-3 rounded-3 border-start border-4 border-primary bg-light mb-3">
        <div class="small text-dark">${DG.esc(aiSummary.summary)}</div>
        <div class="mt-2 d-flex flex-wrap align-items-center gap-2">
          <span class="text-muted fw-semibold" style="font-size:11px;">CITED EVIDENCE:</span>
          ${renderCitationBadges(aiSummary.cited_evidence_ids)}
        </div>
      </div>
      <div class="row g-3 mb-2">
        ${findingsHtml ? `
        <div class="col-lg-7">
          <div class="fw-bold text-uppercase text-secondary mb-2" style="font-size:11px;">Key Evidence-Backed Findings</div>
          <ul class="small ps-3 mb-0">${findingsHtml}</ul>
        </div>` : ""}
        ${checksHtml ? `
        <div class="col-lg-5">
          <div class="fw-bold text-uppercase text-secondary mb-2" style="font-size:11px;">Recommended Next Verification Checks</div>
          ${checksHtml}
        </div>` : ""}
      </div>
      <div class="mt-2 p-2 px-3 rounded-3 bg-warning-subtle bg-opacity-25 border border-warning-subtle small text-dark">
        <i class="bi bi-shield-exclamation text-warning me-1"></i><strong>Uncertainty &amp; Disclaimer:</strong> ${DG.esc(aiSummary.uncertainty_note)} ${DG.esc(aiSummary.disclaimer)}
      </div>
    `;
  }

  function bindAiSummaryHandlers() {
    async function triggerSummary(mode, btn) {
      if (btn) btn.disabled = true;
      try {
        await DG.api(`/api/incidents/${incidentId}/ai-summary`, {
          method: "POST",
          body: JSON.stringify({ mode }),
        });
        DG.toast("Generated guardrailed RCA summary.", "success");
        loadDetail();
      } catch (err) {
        DG.toast(err.message, "error");
        if (btn) btn.disabled = false;
      }
    }

    const genBtn = document.getElementById("genAiSummaryBtn");
    if (genBtn) genBtn.addEventListener("click", () => triggerSummary("auto", genBtn));
    const detBtn = document.getElementById("genAiDetBtn");
    if (detBtn) detBtn.addEventListener("click", () => triggerSummary("deterministic", detBtn));

    document.querySelectorAll(".ev-jump-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = btn.dataset.cid;
        const target = document.getElementById(`evidence_${cid}`);
        if (!target) return;
        target.scrollIntoView({ behavior: "smooth", block: "center" });
        target.style.boxShadow = "0 0 0 3px rgba(37, 99, 235, 0.35)";
        target.style.borderColor = "#2563eb";
        setTimeout(() => {
          target.style.boxShadow = "";
          target.style.borderColor = "";
        }, 1800);
      });
    });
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
