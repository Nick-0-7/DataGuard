(function () {
  let cy = null;
  let allAssets = [];

  function resetInspector() {
    const panel = document.getElementById("lineageInspector");
    if (!panel) return;
    panel.innerHTML = `
      <div class="dg-empty">
        <i class="bi bi-cursor"></i>
        <div class="fw-semibold text-dark">Select a Dataset Node</div>
        <div class="small">Inspect metadata, upstream sources, downstream dependent assets, and potential business impact.</div>
      </div>
    `;
  }

  async function refreshAssetDropdown(focusId = null) {
    const sel = document.getElementById("lineageFocusSelect");
    if (!sel) return null;
    const assetsResp = await DG.api("/api/assets");
    allAssets = assetsResp.assets || [];
    const validFocus = focusId && allAssets.some((a) => a.id === focusId) ? focusId : null;
    sel.innerHTML = `<option value="">All Assets (No Highlight)</option>` +
      allAssets.map((a) => `<option value="${a.id}" ${validFocus === a.id ? "selected" : ""}>${DG.esc(a.display_name)}</option>`).join("");
    return validFocus;
  }

  async function loadLineage(focusId = null) {
    try {
      const validFocus = await refreshAssetDropdown(focusId);
      const url = validFocus ? `/api/lineage?focus_asset_id=${validFocus}` : "/api/lineage";
      const data = await DG.api(url);

      renderGraph(data.elements);
      if (validFocus) {
        inspectAsset(validFocus);
      } else {
        resetInspector();
      }
    } catch (err) {
      DG.toast(err.message, "error");
    }
  }

  function renderGraph(elements) {
    const container = document.getElementById("cyLineage");
    if (typeof cytoscape === "undefined") {
      container.innerHTML = `<div class="dg-empty h-100 d-flex flex-column justify-content-center"><i class="bi bi-wifi-off text-warning"></i><div class="fw-semibold text-dark">Graph library unavailable</div><div class="small">Cytoscape.js could not load from CDN. Check internet access and reload.</div></div>`;
      return;
    }
    if (cy) cy.destroy();

    // Compute deterministic horizontal layers for clean DAG layout
    const layerGroups = {};
    elements.filter((e) => !e.data.source).forEach((n) => {
      const l = n.data.layer || 0;
      if (!layerGroups[l]) layerGroups[l] = [];
      layerGroups[l].push(n.data.id);
    });

    cy = cytoscape({
      container,
      elements,
      style: [
        {
          selector: "node",
          style: {
            shape: "round-rectangle",
            width: 175,
            height: 64,
            "background-color": "#ffffff",
            "border-width": 3,
            "border-color": "#10b981",
            label: (ele) => `${ele.data("label")}\n${DG.fmtNum(ele.data("record_count"))} rows • Trust ${ele.data("trust_score")}`,
            "text-wrap": "wrap",
            "text-max-width": "160px",
            "text-valign": "center",
            "text-halign": "center",
            "font-family": "Inter, sans-serif",
            "font-size": 11,
            "font-weight": 600,
            color: "#0f172a",
            "text-justification": "center",
            "shadow-blur": 12,
            "shadow-color": "#0f172a",
            "shadow-opacity": 0.08,
          },
        },
        {
          selector: 'node[?is_report]',
          style: {
            "background-color": "#f5f3ff",
            "border-style": "double",
            "border-width": 4,
          },
        },
        {
          selector: 'node[health_status = "healthy"]',
          style: { "border-color": "#10b981" },
        },
        {
          selector: 'node[health_status = "warning"]',
          style: { "border-color": "#f59e0b", "background-color": "#fffbeb" },
        },
        {
          selector: 'node[health_status = "critical"]',
          style: { "border-color": "#ef4444", "background-color": "#fef2f2" },
        },
        {
          selector: 'node[highlighted = "origin"]',
          style: {
            "border-color": "#dc2626",
            "border-width": 5,
            "background-color": "#fee2e2",
          },
        },
        {
          selector: 'node[highlighted = "impacted"]',
          style: {
            "border-color": "#ea580c",
            "border-width": 4,
            "background-color": "#fff7ed",
          },
        },
        {
          selector: "edge",
          style: {
            width: 2.5,
            "line-color": "#64748b",
            "target-arrow-color": "#64748b",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            label: "data(relationship_type)",
            "font-size": 9,
            color: "#64748b",
            "text-background-color": "#f8fafc",
            "text-background-opacity": 0.9,
            "text-background-padding": "2px",
          },
        },
        {
          selector: "edge[?highlighted]",
          style: {
            width: 4,
            "line-color": "#ef4444",
            "target-arrow-color": "#ef4444",
            "line-style": "solid",
          },
        },
      ],
      layout: {
        name: "preset",
        positions: (node) => {
          const l = node.data("layer") || 0;
          const siblings = layerGroups[l] || [node.id()];
          const idx = siblings.indexOf(node.id());
          const xGap = 240;
          const yGap = 140;
          const yOffset = ((siblings.length - 1) * yGap) / 2;
          return { x: 120 + l * xGap, y: 260 + idx * yGap - yOffset };
        },
      },
      wheelSensitivity: 0.25,
    });

    cy.fit(undefined, 40);

    cy.on("tap", "node", (evt) => {
      const assetId = evt.target.data("asset_id");
      document.getElementById("lineageFocusSelect").value = String(assetId);
      loadLineage(assetId);
    });
  }

  async function inspectAsset(assetId) {
    const panel = document.getElementById("lineageInspector");
    panel.innerHTML = `<div class="text-center py-4 text-muted"><div class="spinner-border spinner-border-sm text-primary me-2"></div>Loading dependencies...</div>`;
    try {
      const data = await DG.api(`/api/lineage/${assetId}/dependencies`);
      const a = data.asset;
      const up = data.upstream;
      const down = data.downstream;

      const upHtml = up.length
        ? up.map((u) => `
          <div class="p-2 mb-2 rounded-3 bg-light border small">
            <div class="d-flex justify-content-between align-items-center">
              <a href="/assets/${u.asset.id}" class="fw-semibold text-decoration-none">${DG.esc(u.asset.display_name)}</a>
              ${DG.badge(u.asset.health_status)}
            </div>
            <div class="text-muted mt-1" style="font-size:11px;">${DG.esc(u.path_names.join(" → "))}</div>
          </div>
        `).join("")
        : `<div class="small text-muted">Source dataset (no upstream dependencies).</div>`;

      const downHtml = down.affected_assets.length
        ? down.affected_assets.map((d) => `
          <div class="p-2 mb-2 rounded-3 border small" style="background:${d.is_report ? "#faf5ff" : "#fff7ed"};border-color:${d.is_report ? "#ddd6fe" : "#fed7aa"} !important;">
            <div class="d-flex justify-content-between align-items-center gap-1">
              <a href="/assets/${d.asset_id}" class="fw-semibold text-decoration-none text-dark">${DG.esc(d.display_name)}</a>
              <div>${d.is_report ? '<span class="dg-badge dg-badge-report" style="font-size:9.5px;">Report</span> ' : ''}${DG.badge(d.health_status)}</div>
            </div>
            <div class="text-muted mt-1" style="font-size:11px;">Owner: ${DG.esc(d.owner_name)} &bull; Path: ${DG.esc(d.path_display)}</div>
            <div class="text-danger mt-1" style="font-size:11px;">${DG.esc(d.business_impact)}</div>
          </div>
        `).join("")
        : `<div class="small text-muted">No downstream consumers depend on this dataset.</div>`;

      panel.innerHTML = `
        <div class="d-flex justify-content-between align-items-start mb-2">
          <div>
            <span class="dg-mono badge text-bg-light border">${DG.esc(a.asset_code)}</span>
            <h3 class="h5 fw-bold mt-1 mb-0">${DG.esc(a.display_name)}</h3>
            <div class="dg-mono small text-muted">${DG.esc(a.name)}</div>
          </div>
          ${DG.badge(a.health_status)}
        </div>
        <div class="row g-2 my-2 text-center">
          <div class="col-4"><div class="p-2 rounded bg-light border"><div style="font-size:10px;" class="text-muted">RECORDS</div><div class="fw-bold small">${DG.fmtNum(a.current_record_count)}</div></div></div>
          <div class="col-4"><div class="p-2 rounded bg-light border"><div style="font-size:10px;" class="text-muted">QUALITY</div><div class="fw-bold small">${a.quality_score.toFixed(1)}</div></div></div>
          <div class="col-4"><div class="p-2 rounded bg-light border"><div style="font-size:10px;" class="text-muted">TRUST</div><div class="fw-bold small">${a.trust_score.toFixed(1)}</div></div></div>
        </div>
        <div class="small text-muted mb-3">${DG.esc(a.description)}</div>
        <div class="d-flex gap-2 mb-3">
          <a href="/assets/${a.id}" class="btn btn-sm btn-dg-primary flex-grow-1">Open Dataset Details</a>
        </div>

        <hr class="my-3">
        <div class="fw-bold small text-uppercase text-secondary mb-2"><i class="bi bi-arrow-down-left-square me-1"></i>Upstream Dependencies (${up.length})</div>
        ${upHtml}

        <div class="fw-bold small text-uppercase text-danger mt-3 mb-2"><i class="bi bi-arrow-up-right-square me-1"></i>Downstream Impact (${down.total_affected} total, ${down.total_reports_affected} report(s))</div>
        ${downHtml}
      `;
    } catch (err) {
      panel.innerHTML = `<div class="alert alert-danger small">${DG.esc(err.message)}</div>`;
    }
  }

  async function loadManageModal() {
    const upSel = document.getElementById("edgeUpstreamSelect");
    const downSel = document.getElementById("edgeDownstreamSelect");
    const tbody = document.getElementById("lineageEdgesTableBody");
    const countLbl = document.getElementById("edgeCountLabel");
    const errBox = document.getElementById("addLineageError");
    if (!upSel || !downSel || !tbody) return;

    if (errBox) errBox.classList.add("d-none");

    try {
      const [assetsResp, relResp] = await Promise.all([
        DG.api("/api/assets"),
        DG.api("/api/lineage/relationships"),
      ]);
      allAssets = assetsResp.assets || [];
      const opts = allAssets
        .map((a) => `<option value="${a.id}">${DG.esc(a.display_name)} (${DG.esc(a.name)})</option>`)
        .join("");
      upSel.innerHTML = opts;
      downSel.innerHTML = opts;
      if (allAssets.length > 1) downSel.selectedIndex = 1;

      const edges = relResp.relationships || [];
      if (countLbl) countLbl.textContent = String(edges.length);

      if (!edges.length) {
        tbody.innerHTML = `<tr><td colspan="4" class="text-center py-3 text-muted small">No lineage relationships configured yet.</td></tr>`;
        return;
      }

      tbody.innerHTML = edges.map((e) => `
        <tr>
          <td class="small fw-semibold">
            <span class="dg-mono">${DG.esc(e.upstream_name || e.upstream_asset_id)}</span>
            <i class="bi bi-arrow-right text-muted mx-1"></i>
            <span class="dg-mono">${DG.esc(e.downstream_name || e.downstream_asset_id)}</span>
          </td>
          <td><span class="badge text-bg-light border">${DG.esc(e.relationship_type)}</span></td>
          <td class="small text-muted">${DG.esc(e.transformation_notes || "—")}</td>
          <td class="text-end">
            <button type="button" class="btn btn-sm btn-outline-danger py-0 px-2 del-edge-btn" data-edge-id="${e.id}" data-label="${DG.esc((e.upstream_name || e.upstream_asset_id) + ' → ' + (e.downstream_name || e.downstream_asset_id))}" title="Delete link">
              <i class="bi bi-trash3"></i>
            </button>
          </td>
        </tr>
      `).join("");

      tbody.querySelectorAll(".del-edge-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const edgeId = Number(btn.dataset.edgeId);
          const label = btn.dataset.label;
          if (!confirm(`Remove lineage link "${label}"? Trust scores will be recalculated.`)) return;
          btn.disabled = true;
          try {
            const out = await DG.api(`/api/lineage/relationships/${edgeId}`, { method: "DELETE" });
            DG.toast(out.message || "Lineage link removed.", "success");
            const focusVal = document.getElementById("lineageFocusSelect").value;
            await Promise.all([
              loadManageModal(),
              loadLineage(focusVal ? Number(focusVal) : null),
            ]);
          } catch (err) {
            DG.toast(err.message, "error");
            btn.disabled = false;
          }
        });
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="4" class="text-center py-3 text-danger small">${DG.esc(err.message)}</td></tr>`;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    const params = new URLSearchParams(window.location.search);
    const initialFocus = params.get("focus") ? Number(params.get("focus")) : null;
    loadLineage(initialFocus);

    document.getElementById("lineageFocusSelect").addEventListener("change", (e) => {
      const val = e.target.value ? Number(e.target.value) : null;
      loadLineage(val);
    });
    document.getElementById("cyFitBtn").addEventListener("click", () => cy && cy.fit(undefined, 40));
    document.getElementById("cyZoomInBtn").addEventListener("click", () => cy && cy.zoom(cy.zoom() * 1.2));
    document.getElementById("cyZoomOutBtn").addEventListener("click", () => cy && cy.zoom(cy.zoom() * 0.8));
    document.getElementById("cyResetBtn").addEventListener("click", () => {
      document.getElementById("lineageFocusSelect").value = "";
      loadLineage(null);
    });

    const manageModalEl = document.getElementById("manageLineageModal");
    if (manageModalEl) {
      manageModalEl.addEventListener("show.bs.modal", loadManageModal);
    }

    const addForm = document.getElementById("addLineageForm");
    if (addForm) {
      addForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const errBox = document.getElementById("addLineageError");
        const submitBtn = document.getElementById("addLineageSubmitBtn");
        errBox.classList.add("d-none");
        submitBtn.disabled = true;

        try {
          const payload = {
            upstream_asset_id: Number(document.getElementById("edgeUpstreamSelect").value),
            downstream_asset_id: Number(document.getElementById("edgeDownstreamSelect").value),
            relationship_type: document.getElementById("edgeTypeSelect").value,
            transformation_notes: document.getElementById("edgeNotesInput").value.trim(),
          };
          await DG.api("/api/lineage/relationships", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          document.getElementById("edgeNotesInput").value = "";
          DG.toast("Lineage link added and trust scores recalculated.", "success");
          const focusVal = document.getElementById("lineageFocusSelect").value;
          await Promise.all([
            loadManageModal(),
            loadLineage(focusVal ? Number(focusVal) : null),
          ]);
        } catch (err) {
          errBox.textContent = err.message;
          errBox.classList.remove("d-none");
        } finally {
          submitBtn.disabled = false;
        }
      });
    }
  });

  window.dgRefreshPage = () => {
    const val = document.getElementById("lineageFocusSelect").value;
    loadLineage(val ? Number(val) : null);
  };
})();
