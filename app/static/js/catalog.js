(function () {
  let cachedAssets = [];

  async function loadCatalog() {
    const q = document.getElementById("catalogSearch").value.trim();
    const domain = document.getElementById("catalogDomain").value;
    const health = document.getElementById("catalogHealth").value;
    const [sort_by, order] = document.getElementById("catalogSort").value.split(":");

    const params = new URLSearchParams({ sort_by, order });
    if (q) params.set("q", q);
    if (domain) params.set("domain", domain);
    if (health) params.set("health", health);

    try {
      const data = await DG.api(`/api/assets?${params.toString()}`);
      cachedAssets = data.assets;
      populateDropdowns(data.domains, data.assets);
      renderTable(data.assets);
    } catch (err) {
      DG.toast(err.message, "error");
    }
  }

  function populateDropdowns(domains, assets) {
    const domainSel = document.getElementById("catalogDomain");
    const currDomain = domainSel.value;
    domainSel.innerHTML = `<option value="">All Domains</option>` +
      domains.map((d) => `<option value="${DG.esc(d)}" ${d === currDomain ? "selected" : ""}>${DG.esc(d)}</option>`).join("");

    const upSel = document.getElementById("regUpstreamSelect");
    const targetSel = document.getElementById("uploadTargetAsset");
    if (upSel && upSel.options.length <= 1) {
      upSel.innerHTML = `<option value="">None</option>` +
        assets.map((a) => `<option value="${a.id}">${DG.esc(a.name)}</option>`).join("");
    }
    if (targetSel && targetSel.options.length <= 1) {
      targetSel.innerHTML = `<option value="">Register as new dataset</option>` +
        assets.map((a) => `<option value="${a.id}">Update existing: ${DG.esc(a.name)}</option>`).join("");
    }
  }

  function renderTable(assets) {
    const tbody = document.getElementById("catalogTableBody");
    if (!assets.length) {
      tbody.innerHTML = `<tr><td colspan="11" class="dg-empty py-4"><i class="bi bi-database"></i>No datasets match your current filters.</td></tr>`;
      return;
    }
    tbody.innerHTML = assets.map((a) => `
      <tr>
        <td class="dg-mono text-secondary fw-semibold">${DG.esc(a.asset_code)}</td>
        <td>
          <a href="/assets/${a.id}" class="fw-bold text-decoration-none text-dark">${DG.esc(a.display_name)}</a>
          ${a.is_report ? `<span class="dg-badge dg-badge-report ms-1" style="font-size:10px;">Report</span>` : ""}
          <div class="dg-mono text-muted" style="font-size:11px;">${DG.esc(a.name)}</div>
        </td>
        <td>${DG.esc(a.business_domain)}</td>
        <td>
          <div class="small fw-semibold">${DG.esc(a.owner_name)}</div>
          <div class="text-muted" style="font-size:11px;">${DG.esc(a.owner_email)}</div>
        </td>
        <td class="small text-secondary">${DG.esc(a.source_type)}</td>
        <td class="text-end fw-semibold">
          ${DG.fmtNum(a.current_record_count)}
          ${a.baseline_record_count > 0 && a.current_record_count !== a.baseline_record_count
            ? `<div class="text-danger" style="font-size:10.5px;">exp. ${DG.fmtNum(a.baseline_record_count)}</div>` : ""}
        </td>
        <td>${DG.badge(a.health_status)}</td>
        <td>
          <div class="fw-semibold small">${a.quality_score.toFixed(1)}</div>
          <div class="dg-score-bar" style="width:60px;"><div class="dg-score-fill" style="width:${a.quality_score}%;background:${DG.scoreColor(a.quality_score)};"></div></div>
        </td>
        <td>${DG.trustBadge(a.trust_score)}</td>
        <td class="small text-muted">${DG.fmtDate(a.last_updated_at)}</td>
        <td class="text-end text-nowrap">
          <a href="/assets/${a.id}" class="btn btn-sm btn-light border py-0 px-2" title="View Details"><i class="bi bi-eye"></i></a>
          <button class="btn btn-sm btn-light border py-0 px-2 ms-1 edit-asset-btn" data-id="${a.id}" title="Edit Metadata"><i class="bi bi-pencil"></i></button>
        </td>
      </tr>
    `).join("");

    tbody.querySelectorAll(".edit-asset-btn").forEach((btn) => {
      btn.addEventListener("click", () => openEditModal(Number(btn.dataset.id)));
    });
  }

  function openEditModal(assetId) {
    const asset = cachedAssets.find((a) => a.id === assetId);
    if (!asset) return;
    document.getElementById("editAssetId").value = asset.id;
    document.getElementById("editDisplayName").value = asset.display_name;
    document.getElementById("editDomain").value = asset.business_domain;
    document.getElementById("editDescription").value = asset.description;
    document.getElementById("editOwnerName").value = asset.owner_name;
    document.getElementById("editOwnerEmail").value = asset.owner_email;
    document.getElementById("editStorage").value = asset.storage_location;
    document.getElementById("editSla").value = asset.expected_freshness_hours;
    bootstrap.Modal.getOrCreateInstance(document.getElementById("editAssetModal")).show();
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadCatalog();
    let timer;
    document.getElementById("catalogSearch").addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(loadCatalog, 220);
    });
    ["catalogDomain", "catalogHealth", "catalogSort"].forEach((id) => {
      document.getElementById(id).addEventListener("change", loadCatalog);
    });

    // Register Asset submit
    document.getElementById("registerAssetForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const payload = Object.fromEntries(fd.entries());
      payload.is_report = e.target.querySelector('[name="is_report"]').checked;
      payload.expected_freshness_hours = Number(payload.expected_freshness_hours || 24);
      payload.baseline_record_count = Number(payload.baseline_record_count || 0);
      if (!payload.upstream_asset_id) delete payload.upstream_asset_id;
      try {
        const res = await DG.api("/api/assets", { method: "POST", body: JSON.stringify(payload) });
        bootstrap.Modal.getInstance(document.getElementById("registerAssetModal")).hide();
        e.target.reset();
        DG.toast(`Registered dataset '${res.asset.name}' (${res.asset.asset_code}).`, "success");
        loadCatalog();
      } catch (err) {
        DG.toast(err.message, "error");
      }
    });

    // Edit Asset submit
    document.getElementById("editAssetForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const id = document.getElementById("editAssetId").value;
      const payload = {
        display_name: document.getElementById("editDisplayName").value,
        business_domain: document.getElementById("editDomain").value,
        description: document.getElementById("editDescription").value,
        owner_name: document.getElementById("editOwnerName").value,
        owner_email: document.getElementById("editOwnerEmail").value,
        storage_location: document.getElementById("editStorage").value,
        expected_freshness_hours: Number(document.getElementById("editSla").value),
      };
      try {
        await DG.api(`/api/assets/${id}`, { method: "PUT", body: JSON.stringify(payload) });
        bootstrap.Modal.getInstance(document.getElementById("editAssetModal")).hide();
        DG.toast("Dataset metadata updated.", "success");
        loadCatalog();
      } catch (err) {
        DG.toast(err.message, "error");
      }
    });

    // CSV Upload & Profiling
    document.getElementById("uploadCsvForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("uploadCsvSubmitBtn");
      btn.disabled = true;
      btn.textContent = "Profiling CSV...";
      try {
        const fd = new FormData(e.target);
        const res = await DG.api("/api/assets/upload", { method: "POST", body: fd });
        bootstrap.Modal.getInstance(document.getElementById("uploadCsvModal")).hide();
        e.target.reset();
        DG.toast(
          `Profiled '${res.asset.name}': ${DG.fmtNum(res.profile.row_count)} rows, ${res.profile.column_count} columns.`,
          "success"
        );
        loadCatalog();
      } catch (err) {
        DG.toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Upload & Profile";
      }
    });
  });

  window.dgRefreshPage = loadCatalog;
})();
