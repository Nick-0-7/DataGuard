/* Shared DataGuard frontend helpers, RBAC utilities, notifications & global actions */
window.DG = (function () {
  function esc(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(message, type = "info", duration = 4500) {
    const stack = document.getElementById("dgToasts");
    if (!stack) return;
    const icons = {
      success: "bi-check-circle-fill text-success",
      error: "bi-x-circle-fill text-danger",
      warning: "bi-exclamation-triangle-fill text-warning",
      info: "bi-info-circle-fill text-info",
    };
    const el = document.createElement("div");
    el.className = `dg-toast ${type}`;
    el.innerHTML = `<i class="bi ${icons[type] || icons.info} fs-5"></i><div class="flex-grow-1">${esc(message)}</div>`;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s ease";
      setTimeout(() => el.remove(), 260);
    }, duration);
  }

  async function api(url, options = {}) {
    const headers = options.headers || {};
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(url, { ...options, headers });
    let data = {};
    try {
      data = await res.json();
    } catch (_) {
      data = {};
    }
    if (res.status === 401 && !url.includes("/api/auth/login")) {
      window.location.href = "/login";
      throw new Error("Session expired.");
    }
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function badge(value, label = null) {
    const v = String(value || "unknown").toLowerCase();
    const text = label || v.replace(/_/g, " ");
    return `<span class="dg-badge dg-badge-${esc(v)}">${esc(text)}</span>`;
  }

  function trustBadge(score) {
    const s = Number(score || 0);
    if (s >= 80) return `<span class="dg-badge dg-badge-high-trust">${s.toFixed(1)} &bull; High</span>`;
    if (s >= 60) return `<span class="dg-badge dg-badge-moderate">${s.toFixed(1)} &bull; Moderate</span>`;
    return `<span class="dg-badge dg-badge-low-trust">${s.toFixed(1)} &bull; Low</span>`;
  }

  function fmtDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return esc(iso);
    return d.toLocaleString(undefined, {
      month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
    });
  }

  function fmtNum(n) {
    if (n === null || n === undefined) return "0";
    return Number(n).toLocaleString();
  }

  function scoreColor(score) {
    const s = Number(score || 0);
    if (s >= 80) return "#10b981";
    if (s >= 60) return "#f59e0b";
    return "#ef4444";
  }

  function userRole() {
    return document.body.dataset.userRole || "";
  }

  function isAdmin() {
    return userRole() === "admin";
  }

  function initShell() {
    const sidebar = document.getElementById("dgSidebar");
    const toggle = document.getElementById("dgSidebarToggle");
    if (toggle && sidebar) {
      toggle.addEventListener("click", () => {
        if (window.innerWidth < 992) {
          sidebar.classList.toggle("mobile-open");
        } else {
          sidebar.classList.toggle("collapsed");
        }
      });
    }

    // DB backend indicator
    fetch("/api/health")
      .then((r) => r.json())
      .then((d) => {
        const el = document.getElementById("dgDbBadge");
        if (el && d.db_backend) {
          el.innerHTML = `<i class="bi bi-database-check text-success"></i> DB: ${esc(d.db_backend.toUpperCase())}`;
        }
      })
      .catch(() => {});

    // Quick -80% volume drop demo button
    const simBtn = document.getElementById("dgQuickSimBtn");
    if (simBtn) {
      simBtn.addEventListener("click", async () => {
        if (!confirm("Inject the demo anomaly on 'sales_orders_raw' (10,000 → 2,000 records, -80% drop) and run the full monitoring pipeline?")) return;
        simBtn.disabled = true;
        try {
          const out = await api("/api/simulation/inject", {
            method: "POST",
            body: JSON.stringify({
              asset_name: "sales_orders_raw",
              anomaly_type: "volume_drop",
              params: { target_count: 2000 },
            }),
          });
          const created = (out.quality_scan && out.quality_scan.incidents_created) || [];
          toast(
            `${out.simulation.summary} ${created.length ? `Incident ${created[0].incident_code} raised!` : "Checks updated."}`,
            "warning",
            6000
          );
          if (typeof window.dgRefreshPage === "function") {
            window.dgRefreshPage();
          } else {
            setTimeout(() => window.location.reload(), 900);
          }
        } catch (err) {
          toast(err.message, "error");
        } finally {
          simBtn.disabled = false;
        }
      });
    }

    // Reset Demo button (admin only)
    const resetBtn = document.getElementById("dgResetDemoBtn");
    if (resetBtn) {
      resetBtn.addEventListener("click", async () => {
        if (!confirm("Reset DataGuard to clean baseline state (sales_orders_raw = 10,000 records, clear simulated incidents)?")) return;
        resetBtn.disabled = true;
        try {
          const out = await api("/api/simulation/reset", { method: "POST" });
          toast(out.message || "Demo environment reset.", "success", 4500);
          if (typeof window.dgRefreshPage === "function") {
            window.dgRefreshPage();
          } else {
            setTimeout(() => window.location.reload(), 800);
          }
        } catch (err) {
          toast(err.message, "error");
        } finally {
          resetBtn.disabled = false;
        }
      });
    }
  }

  document.addEventListener("DOMContentLoaded", initShell);

  return { esc, toast, api, badge, trustBadge, fmtDate, fmtNum, scoreColor, userRole, isAdmin };
})();
