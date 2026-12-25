/* Floating DataGuard AI Copilot widget (read-only, live-DB grounded) */
(function () {
  const fab = document.getElementById("dgCopilotFab");
  const fabIcon = document.getElementById("dgCopilotFabIcon");
  const panel = document.getElementById("dgCopilotPanel");
  if (!fab || !panel) return;

  const closeBtn = document.getElementById("dgCopilotCloseBtn");
  const clearBtn = document.getElementById("dgCopilotClearBtn");
  const msgBox = document.getElementById("dgCopilotMessages");
  const suggestionsBox = document.getElementById("dgCopilotSuggestions");
  const modeEl = document.getElementById("dgCopilotMode");
  const ctxEl = document.getElementById("dgCopilotCtx");
  const form = document.getElementById("dgCopilotForm");
  const input = document.getElementById("dgCopilotInput");
  const sendBtn = document.getElementById("dgCopilotSendBtn");

  let loaded = false;
  let sending = false;

  function pageLabel() {
    const p = window.location.pathname;
    if (p.startsWith("/assets/")) return "Dataset view";
    if (p.startsWith("/incidents/")) return "Incident view";
    if (p === "/lineage") return "Lineage";
    if (p === "/quality") return "Quality";
    if (p === "/trust") return "Trust";
    if (p === "/governance") return "Governance";
    if (p === "/catalog") return "Catalog";
    return "Dashboard";
  }

  function starterPrompts() {
    const p = window.location.pathname;
    if (p.startsWith("/incidents/")) {
      return [
        "Summarize this incident and its top evidence",
        "Which downstream reports are affected?",
        "What should I verify before approving?",
      ];
    }
    if (p.startsWith("/assets/")) {
      return [
        "Explain this dataset's trust score and deductions",
        "What downstream assets depend on this dataset?",
        "Are there any active incidents here?",
      ];
    }
    return [
      "Which datasets need attention right now?",
      "If sales_orders_raw drops, what reports break?",
      "What is the monitoring scheduler status?",
    ];
  }

  function updateStatusBadge(aiStatus) {
    if (!aiStatus) return;
    if (aiStatus.configured) {
      modeEl.textContent = `${aiStatus.active_provider.toUpperCase()} • ${aiStatus.active_model || "ready"}`;
      modeEl.className = "dg-copilot-mode live";
    } else {
      modeEl.textContent = "Rule Fallback";
      modeEl.className = "dg-copilot-mode";
    }
  }

  function formatSafeText(raw) {
    // 1. Escape all HTML first (strict XSS protection)
    let safe = DG.esc(raw || "");
    // 2. Allow minimal inline code and bold formatting
    safe = safe.replace(/`([^`]+)`/g, '<code class="dg-copilot-code">$1</code>');
    safe = safe.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    // 3. Preserve line breaks
    safe = safe.replace(/\n/g, "<br>");
    return safe;
  }

  function appendMessage(msg) {
    const wrap = document.createElement("div");
    const isUser = msg.role === "user";
    wrap.className = `dg-copilot-msg ${isUser ? "user" : "assistant"}`;

    let metaHtml = "";
    if (!isUser && msg.generation_mode) {
      const label = msg.generation_mode === "llm"
        ? `<i class="bi bi-stars me-1"></i>${DG.esc(msg.provider || "llm")}`
        : `<i class="bi bi-cpu me-1"></i>Rule fallback`;
      metaHtml = `<div class="dg-copilot-msg-meta">${label}</div>`;
    }

    let citationsHtml = "";
    if (!isUser && Array.isArray(msg.citations) && msg.citations.length) {
      citationsHtml = `<div class="dg-copilot-citations">` +
        msg.citations.map((c) => {
          const safeUrl = (c.url && c.url.startsWith("/")) ? c.url : "/dashboard";
          return `<a href="${DG.esc(safeUrl)}" class="dg-copilot-cite" title="${DG.esc(c.label || c.code)}">${DG.esc(c.code)}</a>`;
        }).join("") +
        `</div>`;
    }

    wrap.innerHTML = `<div class="dg-copilot-bubble">${formatSafeText(msg.content)}${citationsHtml}</div>${metaHtml}`;
    msgBox.appendChild(wrap);
    msgBox.scrollTop = msgBox.scrollHeight;
  }

  function renderWelcome() {
    msgBox.innerHTML = `
      <div class="dg-copilot-empty">
        <div class="dg-copilot-empty-icon"><i class="bi bi-stars"></i></div>
        <div class="fw-bold text-dark mb-1" style="font-size:14px;">Ask DataGuard anything</div>
        <div class="small text-muted">
          I'm grounded in your live catalog, lineage DAG, quality checks, incidents, trust scores, and scheduler status.
        </div>
      </div>
    `;
    renderSuggestions(starterPrompts());
  }

  function renderSuggestions(list) {
    if (!list || !list.length) {
      suggestionsBox.classList.add("d-none");
      suggestionsBox.innerHTML = "";
      return;
    }
    suggestionsBox.classList.remove("d-none");
    suggestionsBox.innerHTML = list.slice(0, 3).map((q) =>
      `<button type="button" class="dg-copilot-chip" data-q="${DG.esc(q)}">${DG.esc(q)}</button>`
    ).join("");
    suggestionsBox.querySelectorAll(".dg-copilot-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        input.value = btn.dataset.q;
        submitMessage();
      });
    });
  }

  function showTyping() {
    removeTyping();
    const el = document.createElement("div");
    el.id = "dgCopilotTyping";
    el.className = "dg-copilot-msg assistant";
    el.innerHTML = `<div class="dg-copilot-bubble dg-copilot-typing"><span></span><span></span><span></span></div>`;
    msgBox.appendChild(el);
    msgBox.scrollTop = msgBox.scrollHeight;
  }

  function removeTyping() {
    const el = document.getElementById("dgCopilotTyping");
    if (el) el.remove();
  }

  async function loadHistory() {
    ctxEl.textContent = `• ${pageLabel()}`;
    try {
      const data = await DG.api("/api/chat/history");
      updateStatusBadge(data.ai_status);
      msgBox.innerHTML = "";
      const messages = data.messages || [];
      if (!messages.length) {
        renderWelcome();
      } else {
        messages.forEach(appendMessage);
        const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
        renderSuggestions((lastAssistant && lastAssistant.follow_ups) || starterPrompts());
      }
      loaded = true;
    } catch (err) {
      modeEl.textContent = "Unavailable";
      msgBox.innerHTML = `<div class="alert alert-danger small m-2">${DG.esc(err.message)}</div>`;
    }
  }

  async function submitMessage() {
    if (sending) return;
    const text = input.value.trim();
    if (!text) return;

    sending = true;
    sendBtn.disabled = true;
    input.value = "";
    input.style.height = "auto";
    suggestionsBox.classList.add("d-none");

    // Remove empty placeholder if present
    const emptyEl = msgBox.querySelector(".dg-copilot-empty");
    if (emptyEl) emptyEl.remove();

    appendMessage({ role: "user", content: text });
    showTyping();

    try {
      const res = await DG.api("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          message: text,
          page_context: window.location.pathname,
        }),
      });
      removeTyping();
      updateStatusBadge(res.ai_status);
      appendMessage(res.assistant_message);
      renderSuggestions(res.assistant_message.follow_ups || []);
    } catch (err) {
      removeTyping();
      appendMessage({
        role: "assistant",
        content: `Sorry, I couldn't complete that request: ${err.message}`,
        generation_mode: "deterministic_fallback",
        citations: [],
      });
    } finally {
      sending = false;
      sendBtn.disabled = false;
      input.focus();
    }
  }

  function togglePanel(open) {
    const shouldOpen = open !== undefined ? open : panel.classList.contains("d-none");
    if (shouldOpen) {
      panel.classList.remove("d-none");
      fab.classList.add("open");
      fabIcon.className = "bi bi-x-lg";
      if (!loaded) loadHistory();
      setTimeout(() => input.focus(), 120);
    } else {
      panel.classList.add("d-none");
      fab.classList.remove("open");
      fabIcon.className = "bi bi-stars";
    }
  }

  fab.addEventListener("click", () => togglePanel());
  closeBtn.addEventListener("click", () => togglePanel(false));

  clearBtn.addEventListener("click", async () => {
    try {
      await DG.api("/api/chat/history", { method: "DELETE" });
      renderWelcome();
      DG.toast("AI Copilot conversation cleared.", "info", 2500);
    } catch (err) {
      DG.toast(err.message, "error");
    }
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submitMessage();
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitMessage();
    }
  });

  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 104) + "px";
  });
})();
