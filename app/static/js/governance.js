(function () {
  async function loadGovernance() {
    const filter = document.getElementById("govDecisionFilter").value;
    const url = filter ? `/api/governance?decision=${encodeURIComponent(filter)}` : "/api/governance";
    try {
      const data = await DG.api(url);
      const c = data.counts;
      document.getElementById("govPending").textContent = DG.fmtNum(c.pending);
      document.getElementById("govApproved").textContent = DG.fmtNum(c.approved);
      document.getElementById("govInvestigating").textContent = DG.fmtNum(c.investigation_requested);
      document.getElementById("govRejected").textContent = DG.fmtNum(c.rejected);

      renderFindings(data.reviews);
      renderHistory(data.history);
      renderAudit(data.audit_logs);
    } catch (err) {
      DG.toast(err.message, "error");
    }
  }

  function renderFindings(reviews) {
    const container = document.getElementById("govFindingsContainer");
    if (!reviews.length) {
      container.innerHTML = `<div class="dg-empty py-4"><i class="bi bi-clipboard2-check text-success"></i>No governance findings in this queue. When an anomaly is detected, a suggested finding appears here for human review.</div>`;
      return;
    }

    const admin = DG.isAdmin();
    container.innerHTML = reviews.map((r) => `
      <div class="border rounded-3 p-3 mb-3 ${r.decision === 'pending' ? 'border-warning bg-warning-subtle bg-opacity-10' : 'bg-light'}">
        <div class="d-flex flex-wrap justify-content-between align-items-start gap-2 mb-2">
          <div>
            <div class="d-flex align-items-center gap-2 flex-wrap">
              <span class="dg-mono badge text-bg-dark">${DG.esc(r.finding_code)}</span>
              ${DG.badge(r.decision)}
              <span class="badge text-bg-light border">Confidence: ${DG.esc(r.confidence_level)}</span>
              <a href="/incidents/${r.incident_id}" class="dg-mono small text-decoration-none">${DG.esc(r.incident_code)}</a>
            </div>
            <h3 class="h6 fw-bold mt-2 mb-0">${DG.esc(r.issue_summary)}</h3>
            <div class="small text-muted">Dataset: <a href="/assets/${r.asset_id}" class="fw-semibold text-decoration-none">${DG.esc(r.asset_name)}</a> &bull; Created ${DG.fmtDate(r.created_at)}</div>
          </div>
        </div>

        <div class="row g-2 small mb-3">
          <div class="col-md-6">
            <div class="p-2 rounded bg-white border h-100">
              <div class="fw-bold text-secondary mb-1">Probable Cause</div>
              <div>${DG.esc(r.probable_cause || "Pending RCA")}</div>
            </div>
          </div>
          <div class="col-md-6">
            <div class="p-2 rounded bg-white border h-100">
              <div class="fw-bold text-secondary mb-1">Supporting Evidence</div>
              <div>${DG.esc(r.evidence_summary || "See incident details.")}</div>
            </div>
          </div>
          <div class="col-12">
            <div class="p-2 rounded bg-white border">
              <span class="fw-bold text-primary">Suggested Action:</span> ${DG.esc(r.suggested_action)}
            </div>
          </div>
        </div>

        ${admin ? `
          <div class="d-flex flex-column flex-md-row gap-2 align-items-stretch align-items-md-center">
            <input type="text" class="form-control form-control-sm flex-grow-1 gov-notes-input" id="notes_${r.id}" placeholder="Add review decision notes (saved to audit log)..." value="${DG.esc(r.notes)}">
            <div class="d-flex gap-2 flex-wrap">
              <button class="btn btn-sm btn-success gov-action-btn" data-id="${r.id}" data-decision="approved"><i class="bi bi-check-lg me-1"></i>Approve</button>
              <button class="btn btn-sm btn-warning gov-action-btn" data-id="${r.id}" data-decision="investigation_requested"><i class="bi bi-search me-1"></i>Request Investigation</button>
              <button class="btn btn-sm btn-danger gov-action-btn" data-id="${r.id}" data-decision="rejected"><i class="bi bi-x-lg me-1"></i>Reject</button>
            </div>
          </div>
        ` : `
          <div class="small text-muted"><i class="bi bi-lock me-1"></i>Administrator approval required to submit decisions.${r.notes ? ` Latest note: <em>${DG.esc(r.notes)}</em>` : ""}</div>
        `}
      </div>
    `).join("");

    container.querySelectorAll(".gov-action-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.id);
        const decision = btn.dataset.decision;
        const notes = document.getElementById(`notes_${id}`).value.trim();
        btn.disabled = true;
        try {
          const out = await DG.api(`/api/governance/${id}/decision`, {
            method: "POST",
            body: JSON.stringify({ decision, notes }),
          });
          DG.toast(out.message, "success");
          loadGovernance();
        } catch (err) {
          DG.toast(err.message, "error");
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  function renderHistory(list) {
    const tbody = document.getElementById("govHistoryBody");
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="text-center py-3 text-muted small">No decisions recorded yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = list.map((h) => `
      <tr>
        <td class="dg-mono fw-semibold">${DG.esc(h.finding_code)}</td>
        <td class="small fw-semibold">${DG.esc(h.asset_name)}</td>
        <td>${DG.badge(h.decision)}</td>
        <td class="small">${DG.esc(h.reviewer_name || "Admin")}</td>
        <td class="small text-secondary">${DG.esc(h.notes || "—")}</td>
        <td class="small text-muted">${DG.fmtDate(h.reviewed_at)}</td>
      </tr>
    `).join("");
  }

  function renderAudit(logs) {
    const el = document.getElementById("govAuditList");
    if (!logs.length) {
      el.innerHTML = `<div class="small text-muted py-3 text-center">No audit events recorded yet.</div>`;
      return;
    }
    el.innerHTML = logs.slice(0, 10).map((a) => `
      <div class="py-2 border-bottom small">
        <div class="text-dark">${DG.esc(a.description)}</div>
        <div class="text-muted" style="font-size:11px;">${DG.esc(a.actor_name)} &bull; ${DG.fmtDate(a.created_at)}</div>
      </div>
    `).join("");
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadGovernance();
    document.getElementById("govDecisionFilter").addEventListener("change", loadGovernance);
  });

  window.dgRefreshPage = loadGovernance;
})();
