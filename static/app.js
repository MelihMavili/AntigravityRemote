(() => {
  "use strict";

  const feedEl = document.getElementById("feed");
  const emptyEl = document.getElementById("empty-state");
  const convIdEl = document.getElementById("conv-id");
  const agentBadgeEl = document.getElementById("agent-badge");
  const agentBadgeTextEl = document.getElementById("agent-badge-text");
  const cdpBadgeEl = document.getElementById("cdp-badge");
  const wsBadgeEl = document.getElementById("ws-badge");
  const jumpBtn = document.getElementById("jump-btn");
  const toastEl = document.getElementById("toast");
  const formEl = document.getElementById("prompt-form");
  const inputEl = document.getElementById("prompt-input");
  const sendBtn = document.getElementById("send-btn");

  // Hamburger menu navigation
  const menuBtn = document.getElementById("menu-btn");
  const navMenu = document.getElementById("nav-menu");
  const navBackdrop = document.getElementById("nav-backdrop");
  const providerListEl = document.getElementById("provider-list");
  const composerControlsEl = document.getElementById("composer-controls");
  const modelSelectEl = document.getElementById("model-select");
  const effortSelectEl = document.getElementById("effort-select");
  const projectSelectEl = document.getElementById("project-select");
  const navItems = Array.from(document.querySelectorAll(".nav-item"));
  const menuActionDot = document.getElementById("menu-action-dot");
  const navActionBadge = document.getElementById("nav-action-badge");
  const pageTitleEl = document.getElementById("page-title");
  const views = {
    chat: document.getElementById("view-chat"),
    preview: document.getElementById("view-preview"),
    reports: document.getElementById("view-reports"),
  };
  const viewTitles = {
    chat: "Antigravity Remote",
    preview: "Live IDE & Preview",
    reports: "Visual Reports",
  };

  // Approval action bar
  const actionBarEl = document.getElementById("action-bar");
  const actionContextEl = document.getElementById("action-context");
  const actionButtonsEl = document.getElementById("action-buttons");

  // Preview, Desktop Windows & Live Watch
  const captureSourceEl = document.getElementById("capture-source");
  const captureWindowsGroup = document.getElementById("capture-windows-group");
  const btnRefreshWindows = document.getElementById("btn-refresh-windows");
  const liveIntervalEl = document.getElementById("live-interval");
  const liveWatchPill = document.getElementById("live-watch-pill");
  const btnCaptureOnce = document.getElementById("btn-capture-once");
  const btnSaveSnapshot = document.getElementById("btn-save-snapshot");
  const latestShotWrap = document.getElementById("latest-shot-wrap");
  const latestShotLink = document.getElementById("latest-shot-link");
  const latestShotImg = document.getElementById("latest-shot-img");
  const liveFrameMeta = document.getElementById("live-frame-meta");
  const shotsGrid = document.getElementById("shots-grid");
  const btnScanPorts = document.getElementById("btn-scan-ports");
  const detectedPortsEl = document.getElementById("detected-ports");
  const previewPortForm = document.getElementById("preview-port-form");
  const previewPortInput = document.getElementById("preview-port-input");
  const previewExternalLink = document.getElementById("preview-external-link");
  const previewFrame = document.getElementById("preview-frame");

  // Reports
  const reportForm = document.getElementById("report-form");
  const reportTitleInput = document.getElementById("report-title-input");
  const reportFreshShot = document.getElementById("report-fresh-shot");
  const btnGenerateReport = document.getElementById("btn-generate-report");
  const btnRefreshReports = document.getElementById("btn-refresh-reports");
  const reportsListEl = document.getElementById("reports-list");

  const renderedNodes = new Map();
  let activeTab = "chat";
  let ws = null;
  let reconnectDelay = 1000;
  let toastTimer = null;
  let isSending = false;

  function showToast(text, kind = "info") {
    toastEl.textContent = text;
    toastEl.className = "toast";
    if (kind === "error") toastEl.classList.add("toast-err");
    if (kind === "ok") toastEl.classList.add("toast-ok");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.classList.add("hidden");
    }, 3500);
  }

  function setMenuOpen(open) {
    navMenu.classList.toggle("hidden", !open);
    navBackdrop.classList.toggle("hidden", !open);
    menuBtn.setAttribute("aria-expanded", String(open));
  }

  menuBtn.addEventListener("click", () => {
    const isHidden = navMenu.classList.contains("hidden");
    setMenuOpen(isHidden);
  });
  navBackdrop.addEventListener("click", () => setMenuOpen(false));
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") setMenuOpen(false);
  });

  function switchTab(tabName) {
    activeTab = tabName;
    for (const btn of navItems) {
      btn.classList.toggle("active", btn.dataset.tab === tabName);
    }
    for (const [key, el] of Object.entries(views)) {
      el.classList.toggle("active", key === tabName);
    }
    if (pageTitleEl) {
      pageTitleEl.textContent = viewTitles[tabName] || "Antigravity Remote";
    }
    if (tabName === "chat") {
      menuActionDot.classList.add("hidden");
    }
    setMenuOpen(false);
    if (tabName === "preview") {
      loadWindows();
      loadScreenshots();
      scanLocalPorts();
      syncLiveWatchTimer();
    } else {
      stopLiveWatchTimer();
      if (tabName === "reports") {
        loadReports();
      }
    }
  }

  for (const btn of navItems) {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  }

  function isNearBottom() {
    return feedEl.scrollHeight - feedEl.scrollTop - feedEl.clientHeight < 90;
  }

  function scrollToBottom({ instant = false } = {}) {
    if (instant) {
      const prev = feedEl.style.scrollBehavior;
      feedEl.style.scrollBehavior = "auto";
      feedEl.scrollTop = feedEl.scrollHeight;
      feedEl.style.scrollBehavior = prev;
    } else {
      feedEl.scrollTop = feedEl.scrollHeight;
    }
    jumpBtn.classList.add("hidden");
  }

  feedEl.addEventListener("scroll", () => {
    if (isNearBottom()) jumpBtn.classList.add("hidden");
  });
  jumpBtn.addEventListener("click", scrollToBottom);

  function setAgentStatus(status) {
    const normalized = String(status || "IDLE").toUpperCase();
    agentBadgeTextEl.textContent = normalized;
    agentBadgeEl.className = "badge";
    if (normalized === "RUNNING") agentBadgeEl.classList.add("badge-running");
    else if (normalized === "ERROR") agentBadgeEl.classList.add("badge-error");
    else agentBadgeEl.classList.add("badge-idle");
  }

  let activeProviderId = "antigravity";
  let activeProviderName = "Antigravity IDE";

  function renderProviders(providers, activeId) {
    if (activeId) activeProviderId = activeId;
    if (!providerListEl || !Array.isArray(providers)) return;
    providerListEl.innerHTML = "";
    for (const p of providers) {
      if (p.id === activeProviderId) activeProviderName = p.name || p.id;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "nav-item" + (p.id === activeProviderId ? " active" : "");
      const label = document.createElement("span");
      label.textContent = p.name || p.id;
      const dot = document.createElement("span");
      dot.className = "prov-dot " + (p.ready ? "prov-dot-ok" : "prov-dot-off");
      dot.title = p.ready ? "Connected" : (p.error || "Offline");
      btn.append(label, dot);
      btn.addEventListener("click", async () => {
        if (p.id === activeProviderId) {
          setMenuOpen(false);
          return;
        }
        try {
          const resp = await fetch("/api/provider", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ provider: p.id }),
          });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok || !data.ok) {
            showToast(data.error || "Failed to switch agent", "error");
          } else {
            showToast(`Switched to ${p.name}`, "ok");
            setMenuOpen(false);
          }
        } catch (err) {
          showToast(`Network error: ${err.message}`, "error");
        }
      });
      providerListEl.appendChild(btn);
    }
    if (activeTab === "chat" && pageTitleEl) {
      pageTitleEl.textContent = activeProviderId === "antigravity" ? "Antigravity Remote" : `${activeProviderName}`;
    }
    inputEl.placeholder = `Send a prompt to ${activeProviderName}...`;
  }

  function syncComposerControlsVisibility() {
    if (!composerControlsEl) return;
    const anyVisible =
      (modelSelectEl && !modelSelectEl.classList.contains("hidden")) ||
      (effortSelectEl && !effortSelectEl.classList.contains("hidden")) ||
      (projectSelectEl && !projectSelectEl.classList.contains("hidden"));
    composerControlsEl.classList.toggle("hidden", !anyVisible);
  }

  async function loadModels() {
    if (!modelSelectEl) return;
    try {
      const resp = await fetch("/api/models");
      const data = await resp.json();
      const models = data.models || [];
      const efforts = data.efforts || [];
      if (models.length === 0) {
        modelSelectEl.classList.add("hidden");
        if (effortSelectEl) effortSelectEl.classList.add("hidden");
        syncComposerControlsVisibility();
        return;
      }
      modelSelectEl.classList.remove("hidden");
      modelSelectEl.innerHTML = "";
      if (activeProviderId !== "antigravity") {
        const defOpt = document.createElement("option");
        defOpt.value = "";
        defOpt.textContent = "Model: Auto";
        modelSelectEl.appendChild(defOpt);
      }
      for (const m of models) {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.label || m.id;
        modelSelectEl.appendChild(opt);
      }
      if (data.selected) {
        modelSelectEl.value = data.selected;
      }

      if (effortSelectEl) {
        if (efforts.length > 0 && modelSelectEl.value.toLowerCase() !== "orchestrator") {
          effortSelectEl.classList.remove("hidden");
          effortSelectEl.innerHTML = "";
          for (const ef of efforts) {
            const opt = document.createElement("option");
            opt.value = ef;
            opt.textContent = ef;
            effortSelectEl.appendChild(opt);
          }
          if (data.effort) {
            effortSelectEl.value = data.effort;
          }
        } else {
          effortSelectEl.classList.add("hidden");
        }
      }
      syncComposerControlsVisibility();
    } catch {
      modelSelectEl.classList.add("hidden");
      if (effortSelectEl) effortSelectEl.classList.add("hidden");
      syncComposerControlsVisibility();
    }
  }

  async function applyModelAndEffort() {
    if (!modelSelectEl) return;
    const model = modelSelectEl.value;
    const isOrch = model.toLowerCase() === "orchestrator";
    const effort = effortSelectEl && !effortSelectEl.classList.contains("hidden") && !isOrch
      ? effortSelectEl.value
      : "";
    if (effortSelectEl && activeProviderId === "antigravity") {
      effortSelectEl.classList.toggle("hidden", isOrch);
    }
    try {
      const resp = await fetch("/api/model", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model, effort }),
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.ok && data.ok) {
        showToast(`Model: ${data.selected || model || "Auto"}`, "ok");
      } else {
        showToast(data.error || "Failed to switch model", "error");
      }
    } catch (err) {
      showToast(`Network error: ${err.message}`, "error");
    }
  }

  if (modelSelectEl) {
    modelSelectEl.addEventListener("change", applyModelAndEffort);
  }
  if (effortSelectEl) {
    effortSelectEl.addEventListener("change", applyModelAndEffort);
  }

  async function loadProjects() {
    if (!projectSelectEl) return;
    if (activeProviderId === "chatgpt_web") {
      projectSelectEl.classList.add("hidden");
      syncComposerControlsVisibility();
      return;
    }
    try {
      const resp = await fetch("/api/projects");
      const data = await resp.json();
      const projects = data.projects || [];
      projectSelectEl.classList.remove("hidden");
      projectSelectEl.innerHTML = "";
      for (const p of projects) {
        const opt = document.createElement("option");
        opt.value = p.path;
        const shortName = p.path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p.path;
        opt.textContent = `Project: ${shortName}`;
        opt.title = p.path;
        projectSelectEl.appendChild(opt);
      }
      const customOpt = document.createElement("option");
      customOpt.value = "__custom__";
      customOpt.textContent = "+ Custom folder...";
      projectSelectEl.appendChild(customOpt);
      if (data.selected) {
        projectSelectEl.value = data.selected;
      }
      syncComposerControlsVisibility();
    } catch {
      projectSelectEl.classList.add("hidden");
      syncComposerControlsVisibility();
    }
  }

  async function applyProject(directory) {
    const dir = String(directory || "").trim();
    if (!dir) return;
    try {
      const resp = await fetch("/api/project", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ directory: dir }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        showToast(data.error || "Failed to switch project", "error");
      } else {
        showToast(`Project: ${data.selected}`, "ok");
        loadProjects();
      }
    } catch (err) {
      showToast(`Network error: ${err.message}`, "error");
    }
  }

  if (projectSelectEl) {
    projectSelectEl.addEventListener("change", () => {
      if (projectSelectEl.value === "__custom__") {
        const custom = window.prompt("Enter full project folder path:");
        if (custom && custom.trim()) {
          applyProject(custom.trim());
        } else {
          loadProjects();
        }
        return;
      }
      applyProject(projectSelectEl.value);
    });
  }

  function setCdpStatus(cdp) {
    const prefix = (cdp && cdp.prefix) || "CDP";
    cdpBadgeEl.className = "badge";
    if (cdp && cdp.ready) {
      cdpBadgeEl.classList.add("badge-ok");
      cdpBadgeEl.textContent = `${prefix} OK`;
      cdpBadgeEl.title = `Ready (${cdp.input_selector || "connected"})`;
    } else if (cdp && cdp.reachable) {
      cdpBadgeEl.classList.add("badge-warn");
      cdpBadgeEl.textContent = `${prefix} ?`;
      cdpBadgeEl.title = cdp.error || "Reachable but not ready";
    } else {
      cdpBadgeEl.classList.add("badge-off");
      cdpBadgeEl.textContent = `${prefix} OFF`;
      cdpBadgeEl.title = (cdp && cdp.error) || "Endpoint unreachable";
    }
  }

  function setWsStatus(state) {
    wsBadgeEl.className = "badge";
    if (state === "live") {
      wsBadgeEl.classList.add("badge-ok");
      wsBadgeEl.textContent = "LIVE";
    } else if (state === "reconnecting") {
      wsBadgeEl.classList.add("badge-warn");
      wsBadgeEl.textContent = "SYNC";
    } else {
      wsBadgeEl.classList.add("badge-off");
      wsBadgeEl.textContent = "OFF";
    }
  }

  function setConversationId(convId) {
    convIdEl.textContent = convId ? `Session: ${convId.slice(0, 8)}` : "No active session";
    convIdEl.title = convId || "";
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function renderActions(actions) {
    const list = Array.isArray(actions) ? actions : [];
    if (list.length === 0) {
      actionBarEl.classList.add("hidden");
      menuActionDot.classList.add("hidden");
      navActionBadge.classList.add("hidden");
      actionButtonsEl.innerHTML = "";
      actionContextEl.textContent = "";
      return;
    }

    actionBarEl.classList.remove("hidden");
    menuActionDot.classList.toggle("hidden", activeTab === "chat");
    navActionBadge.classList.remove("hidden");

    const ctx = list.find((a) => a.context)?.context || "Antigravity IDE is waiting for confirmation.";
    actionContextEl.textContent = ctx;
    actionButtonsEl.innerHTML = "";

    for (const act of list) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn " + (act.kind === "approve" ? "btn-approve" : "btn-reject");
      btn.textContent = act.label;
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          const resp = await fetch("/api/action", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              label: act.label,
              index: act.index,
              action_id: act.action_id || null,
            }),
          });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok || !data.ok) {
            showToast(data.error || "Failed to click approval button", "error");
          } else {
            showToast(`Clicked: ${data.clicked || act.label}`, "ok");
          }
        } catch (err) {
          showToast(`Network error: ${err.message}`, "error");
        } finally {
          btn.disabled = false;
        }
      });
      actionButtonsEl.appendChild(btn);
    }
  }

  function messageKey(msg) {
    if (msg.step_index !== null && msg.step_index !== undefined) {
      return `${msg.conversation_id || ""}:${msg.step_index}:${msg.type}`;
    }
    return `${msg.conversation_id || ""}:${msg.created_at || ""}:${msg.type}:${(msg.text || "").slice(0, 32)}`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatInlineMarkdown(raw) {
    let s = escapeHtml(raw);
    // Inline code first so bold/italic inside code spans are untouched
    const codeTokens = [];
    s = s.replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = codeTokens.length;
      codeTokens.push(`<code>${code}</code>`);
      return `\u0000CODE${idx}\u0000`;
    });
    // Safe http/https markdown links [label](https://...)
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    // Local file:/// markdown links [filename](file:///...) -> clean inline code badge
    s = s.replace(/\[([^\]]+)\]\(file:\/\/\/[^)\s]+\)/g, "<code>$1</code>");
    // Bold **text**
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    // Italic *text*
    s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
    // Restore inline code
    s = s.replace(/\u0000CODE(\d+)\u0000/g, (_, i) => codeTokens[Number(i)] || "");
    return s;
  }

  function renderMarkdownSafe(text) {
    const lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let inCode = false;
    let codeBuf = [];
    let listTag = null;
    let paraBuf = [];

    const flushPara = () => {
      if (paraBuf.length > 0) {
        out.push(`<p>${paraBuf.map(formatInlineMarkdown).join("<br>")}</p>`);
        paraBuf = [];
      }
    };
    const flushList = () => {
      if (listTag) {
        out.push(`</${listTag}>`);
        listTag = null;
      }
    };

    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.startsWith("```")) {
        flushPara();
        flushList();
        if (inCode) {
          out.push(`<pre><code>${escapeHtml(codeBuf.join("\n"))}</code></pre>`);
          codeBuf = [];
          inCode = false;
        } else {
          inCode = true;
        }
        continue;
      }
      if (inCode) {
        codeBuf.push(line);
        continue;
      }
      if (!trimmed) {
        flushPara();
        flushList();
        continue;
      }
      if (/^#{1,3}\s+/.test(trimmed)) {
        flushPara();
        flushList();
        const level = trimmed.match(/^(#{1,3})/)[1].length;
        out.push(`<h${level}>${formatInlineMarkdown(trimmed.replace(/^#{1,3}\s+/, ""))}</h${level}>`);
        continue;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        flushPara();
        if (listTag !== "ul") {
          flushList();
          out.push("<ul>");
          listTag = "ul";
        }
        out.push(`<li>${formatInlineMarkdown(trimmed.replace(/^[-*]\s+/, ""))}</li>`);
        continue;
      }
      if (/^\d+\.\s+/.test(trimmed)) {
        flushPara();
        if (listTag !== "ol") {
          flushList();
          out.push("<ol>");
          listTag = "ol";
        }
        out.push(`<li>${formatInlineMarkdown(trimmed.replace(/^\d+\.\s+/, ""))}</li>`);
        continue;
      }
      flushList();
      paraBuf.push(line);
    }

    flushPara();
    flushList();
    if (inCode && codeBuf.length > 0) {
      out.push(`<pre><code>${escapeHtml(codeBuf.join("\n"))}</code></pre>`);
    }
    return out.join("");
  }

  function createMessageNode(msg) {
    const article = document.createElement("article");
    article.className = "msg";
    let roleLabel = msg.type || "MESSAGE";

    if (msg.type === "USER_INPUT") {
      article.classList.add("msg-user");
      roleLabel = "You";
    } else if (msg.type === "ERROR_MESSAGE") {
      article.classList.add("msg-error");
      roleLabel = "Error";
    } else {
      article.classList.add("msg-planner");
      roleLabel = activeProviderId === "opencode"
        ? "OpenCode"
        : (activeProviderId === "claude_code"
          ? "Claude"
          : (activeProviderId === "codex_cli"
            ? "Codex"
            : (activeProviderId === "chatgpt_web" ? "ChatGPT" : "Antigravity")));
    }

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const roleSpan = document.createElement("span");
    roleSpan.className = "msg-role";
    roleSpan.textContent = roleLabel;
    const timeSpan = document.createElement("span");
    timeSpan.textContent = formatTime(msg.created_at);
    meta.append(roleSpan, timeSpan);
    article.appendChild(meta);

    const body = document.createElement("div");
    body.className = "msg-body";
    if (msg.type === "USER_INPUT") {
      body.textContent = msg.text || "";
    } else {
      body.innerHTML = renderMarkdownSafe(msg.text || "");
    }
    article.appendChild(body);

    if (Array.isArray(msg.tools) && msg.tools.length > 0) {
      const toolsDiv = document.createElement("div");
      toolsDiv.className = "msg-tools";
      for (const t of msg.tools) {
        const chip = document.createElement("span");
        chip.className = "tool-chip";
        chip.textContent = t;
        toolsDiv.appendChild(chip);
      }
      article.appendChild(toolsDiv);
    }
    return article;
  }

  function upsertMessage(msg, { forceScroll = false } = {}) {
    const shouldScroll = forceScroll || isNearBottom();
    emptyEl.classList.add("hidden");
    const key = messageKey(msg);
    const node = createMessageNode(msg);
    if (renderedNodes.has(key)) {
      renderedNodes.get(key).replaceWith(node);
    } else {
      feedEl.appendChild(node);
    }
    renderedNodes.set(key, node);
    if (shouldScroll) scrollToBottom();
    else jumpBtn.classList.remove("hidden");
  }

  function resetFeed(messages) {
    const wasAtBottom = isNearBottom() || renderedNodes.size === 0;
    const prevScrollTop = feedEl.scrollTop;
    renderedNodes.clear();

    const frag = document.createDocumentFragment();
    frag.appendChild(emptyEl);
    if (!messages || messages.length === 0) {
      emptyEl.classList.remove("hidden");
      feedEl.replaceChildren(frag);
      return;
    }

    emptyEl.classList.add("hidden");
    for (const msg of messages) {
      const key = messageKey(msg);
      const node = createMessageNode(msg);
      renderedNodes.set(key, node);
      frag.appendChild(node);
    }

    const prevBehavior = feedEl.style.scrollBehavior;
    feedEl.style.scrollBehavior = "auto";
    feedEl.replaceChildren(frag);
    if (wasAtBottom) {
      feedEl.scrollTop = feedEl.scrollHeight;
      jumpBtn.classList.add("hidden");
    } else {
      feedEl.scrollTop = prevScrollTop;
    }
    feedEl.style.scrollBehavior = prevBehavior;
  }

  // --- Desktop Window Capture, Live Watch & Local Preview ---
  let liveTimer = null;
  let liveInFlight = false;
  let liveFrameCount = 0;

  function parseSelectedSource() {
    const val = captureSourceEl.value || "desktop";
    if (val.startsWith("win:")) {
      return { scope: "window", hwnd: Number(val.slice(4)) };
    }
    return { scope: val, hwnd: null };
  }

  function buildLiveFrameUrl() {
    const { scope, hwnd } = parseSelectedSource();
    const params = new URLSearchParams({ scope, t: String(Date.now()) });
    if (hwnd) params.set("hwnd", String(hwnd));
    return `/api/live-frame?${params.toString()}`;
  }

  async function loadWindows() {
    try {
      const prevVal = captureSourceEl.value;
      const resp = await fetch("/api/windows");
      const data = await resp.json();
      const wins = data.windows || [];
      captureWindowsGroup.innerHTML = "";
      for (const w of wins) {
        const opt = document.createElement("option");
        opt.value = `win:${w.hwnd}`;
        opt.textContent = `${w.title} (${w.width}x${w.height})`;
        captureWindowsGroup.appendChild(opt);
      }
      if (Array.from(captureSourceEl.options).some((o) => o.value === prevVal)) {
        captureSourceEl.value = prevVal;
      }
    } catch {
      // ignore transient errors
    }
  }

  async function fetchLiveFrame({ showErrors = false } = {}) {
    if (liveInFlight) return;
    liveInFlight = true;
    try {
      const url = buildLiveFrameUrl();
      await new Promise((resolve, reject) => {
        const probe = new Image();
        probe.onload = () => {
          latestShotImg.src = url;
          latestShotLink.href = url;
          latestShotWrap.classList.remove("hidden");
          liveFrameCount += 1;
          const label = captureSourceEl.options[captureSourceEl.selectedIndex]?.textContent || "Live";
          const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
          if (liveFrameMeta) {
            liveFrameMeta.textContent = `Frame #${liveFrameCount} · ${nowStr} · ${label}`;
          }
          resolve();
        };
        probe.onerror = () => reject(new Error("Frame capture failed (window closed or unavailable)"));
        probe.src = url;
      });
    } catch (err) {
      if (showErrors) showToast(err.message || "Capture failed", "error");
    } finally {
      liveInFlight = false;
    }
  }

  function stopLiveWatchTimer() {
    if (liveTimer !== null) {
      clearInterval(liveTimer);
      liveTimer = null;
    }
    liveWatchPill.className = "badge badge-idle";
    liveWatchPill.textContent = "PAUSED";
  }

  function syncLiveWatchTimer() {
    stopLiveWatchTimer();
    const ms = Number(liveIntervalEl.value || 0);
    if (ms > 0 && activeTab === "preview" && document.visibilityState === "visible") {
      liveWatchPill.className = "badge badge-ok";
      liveWatchPill.textContent = `LIVE ${ms / 1000}s`;
      fetchLiveFrame({ showErrors: false });
      liveTimer = setInterval(() => fetchLiveFrame({ showErrors: false }), ms);
    }
  }

  btnRefreshWindows.addEventListener("click", async () => {
    btnRefreshWindows.disabled = true;
    await loadWindows();
    btnRefreshWindows.disabled = false;
    showToast("Window list refreshed", "ok");
  });

  liveIntervalEl.addEventListener("change", syncLiveWatchTimer);
  captureSourceEl.addEventListener("change", () => {
    if (Number(liveIntervalEl.value || 0) > 0) {
      fetchLiveFrame({ showErrors: true });
    }
  });
  document.addEventListener("visibilitychange", syncLiveWatchTimer);

  btnCaptureOnce.addEventListener("click", async () => {
    btnCaptureOnce.disabled = true;
    await fetchLiveFrame({ showErrors: true });
    btnCaptureOnce.disabled = false;
  });

  btnSaveSnapshot.addEventListener("click", async () => {
    btnSaveSnapshot.disabled = true;
    try {
      const { scope, hwnd } = parseSelectedSource();
      const payload = hwnd ? { scope, hwnd } : { scope };
      const resp = await fetch("/api/screenshot", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        showToast(data.error || "Snapshot failed", "error");
        return;
      }
      const shot = data.screenshot;
      latestShotImg.src = shot.url;
      latestShotLink.href = shot.url;
      latestShotWrap.classList.remove("hidden");
      showToast("Snapshot saved", "ok");
      loadScreenshots();
    } catch (err) {
      showToast(`Network error: ${err.message}`, "error");
    } finally {
      btnSaveSnapshot.disabled = false;
    }
  });

  async function loadScreenshots() {
    try {
      const resp = await fetch("/api/screenshots");
      const data = await resp.json();
      const shots = data.screenshots || [];
      shotsGrid.innerHTML = "";
      if (shots.length === 0) {
        const p = document.createElement("p");
        p.className = "muted";
        p.textContent = "No screenshots captured yet.";
        shotsGrid.appendChild(p);
        return;
      }
      if (latestShotWrap.classList.contains("hidden")) {
        latestShotImg.src = shots[0].url;
        latestShotLink.href = shots[0].url;
        latestShotWrap.classList.remove("hidden");
      }
      for (const s of shots) {
        const a = document.createElement("a");
        a.className = "shot-thumb";
        a.href = s.url;
        a.target = "_blank";
        a.rel = "noopener";
        const img = document.createElement("img");
        img.src = s.url;
        img.alt = s.filename;
        img.loading = "lazy";
        const cap = document.createElement("span");
        cap.textContent = s.created_at.replace("T", " ");
        a.append(img, cap);
        shotsGrid.appendChild(a);
      }
    } catch {
      // ignore transient errors
    }
  }

  function openPreviewPort(port) {
    const num = Number(port);
    if (!Number.isInteger(num) || num < 1024 || num > 65535) {
      showToast("Enter a valid port (1024-65535)", "error");
      return;
    }
    const url = `/preview/${num}/`;
    previewPortInput.value = String(num);
    previewFrame.src = url;
    previewFrame.classList.remove("hidden");
    previewExternalLink.href = url;
    previewExternalLink.classList.remove("hidden");
  }

  async function scanLocalPorts() {
    try {
      const resp = await fetch("/api/preview/ports");
      const data = await resp.json();
      const ports = data.ports || [];
      detectedPortsEl.innerHTML = "";
      if (ports.length === 0) {
        const p = document.createElement("p");
        p.className = "muted";
        p.textContent = "No common local dev servers detected right now. Enter a custom port below.";
        detectedPortsEl.appendChild(p);
        return;
      }
      for (const item of ports) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary";
        btn.textContent = `127.0.0.1:${item.port}`;
        btn.addEventListener("click", () => openPreviewPort(item.port));
        detectedPortsEl.appendChild(btn);
      }
    } catch {
      // ignore
    }
  }

  btnScanPorts.addEventListener("click", scanLocalPorts);
  previewPortForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    openPreviewPort(previewPortInput.value);
  });

  // --- Visual Reports ---
  async function loadReports() {
    try {
      const resp = await fetch("/api/reports");
      const data = await resp.json();
      const reports = data.reports || [];
      reportsListEl.innerHTML = "";
      if (reports.length === 0) {
        const p = document.createElement("p");
        p.className = "muted";
        p.textContent = "No reports generated yet.";
        reportsListEl.appendChild(p);
        return;
      }
      for (const r of reports) {
        const card = document.createElement("div");
        card.className = "report-item";

        const title = document.createElement("div");
        title.className = "report-item-title";
        title.textContent = r.title || r.id;

        const meta = document.createElement("div");
        meta.className = "report-item-meta";
        meta.textContent = `${(r.created_at || "").replace("T", " ")} · Status: ${r.status || "IDLE"} · ${r.screenshot_count || 0} screenshot(s)`;

        const actions = document.createElement("div");
        actions.className = "btn-row";

        const viewLink = document.createElement("a");
        viewLink.className = "btn btn-primary";
        viewLink.href = r.url;
        viewLink.target = "_blank";
        viewLink.rel = "noopener";
        viewLink.textContent = "View Report";

        const dlLink = document.createElement("a");
        dlLink.className = "btn btn-secondary";
        dlLink.href = r.download_url;
        dlLink.textContent = "Download .html";

        actions.append(viewLink, dlLink);
        card.append(title, meta, actions);
        reportsListEl.appendChild(card);
      }
    } catch {
      // ignore
    }
  }

  btnRefreshReports.addEventListener("click", loadReports);

  reportForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    btnGenerateReport.disabled = true;
    btnGenerateReport.textContent = "Generating...";
    try {
      const resp = await fetch("/api/reports/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: reportTitleInput.value.trim(),
          capture_fresh: reportFreshShot.checked,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        showToast(data.error || "Failed to generate report", "error");
        return;
      }
      reportTitleInput.value = "";
      showToast("Visual report generated", "ok");
      loadReports();
      loadScreenshots();
    } catch (err) {
      showToast(`Network error: ${err.message}`, "error");
    } finally {
      btnGenerateReport.disabled = false;
      btnGenerateReport.textContent = "Generate Visual Report";
    }
  });

  function appendInlineImage(item) {
    const shouldScroll = isNearBottom();
    emptyEl.classList.add("hidden");
    const card = document.createElement("article");
    card.className = "msg-media";

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const role = document.createElement("span");
    role.className = "msg-role";
    role.textContent = "Visual Update";
    const fname = document.createElement("span");
    fname.textContent = item.filename || "";
    meta.append(role, fname);

    const link = document.createElement("a");
    link.href = item.url;
    link.target = "_blank";
    link.rel = "noopener";
    const img = document.createElement("img");
    img.src = item.url;
    img.alt = item.filename || "Visual update";
    img.loading = "lazy";
    link.appendChild(img);

    card.append(meta, link);
    feedEl.appendChild(card);
    if (shouldScroll) scrollToBottom();
    else jumpBtn.classList.remove("hidden");
  }

  function appendInlineReport(item) {
    const shouldScroll = isNearBottom();
    emptyEl.classList.add("hidden");
    const card = document.createElement("article");
    card.className = "msg-report";

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const role = document.createElement("span");
    role.className = "msg-role";
    role.textContent = "Report Ready";
    const fname = document.createElement("span");
    fname.textContent = item.filename || "";
    meta.append(role, fname);

    const title = document.createElement("div");
    title.className = "msg-report-title";
    title.textContent = item.title || "Visual Report";

    const row = document.createElement("div");
    row.className = "btn-row";
    const viewBtn = document.createElement("a");
    viewBtn.className = "btn btn-primary";
    viewBtn.href = item.url;
    viewBtn.target = "_blank";
    viewBtn.rel = "noopener";
    viewBtn.textContent = "Open Report";

    const dlBtn = document.createElement("a");
    dlBtn.className = "btn btn-secondary";
    dlBtn.href = item.download_url;
    dlBtn.textContent = "Download";

    row.append(viewBtn, dlBtn);
    card.append(meta, title, row);
    feedEl.appendChild(card);
    showToast(`New report: ${item.title || item.filename}`, "ok");
    if (shouldScroll) scrollToBottom();
    else jumpBtn.classList.remove("hidden");
  }

  // --- WebSocket Live Stream ---
  function connectWs() {
    setWsStatus("reconnecting");
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${window.location.host}/ws`);

    ws.addEventListener("open", () => {
      reconnectDelay = 1000;
      setWsStatus("live");
    });

    ws.addEventListener("message", (ev) => {
      if (ev.data === "pong") return;
      let payload;
      try {
        payload = JSON.parse(ev.data);
      } catch {
        return;
      }

      if (payload.event === "init") {
        if (payload.providers) renderProviders(payload.providers, payload.provider);
        loadModels();
        loadProjects();
        setConversationId(payload.conversation_id);
        setAgentStatus(payload.status);
        setCdpStatus(payload.cdp);
        renderActions(payload.actions || []);
        resetFeed(payload.messages || []);
      } else if (payload.event === "providers") {
        renderProviders(payload.providers || [], payload.active);
      } else if (payload.event === "conversation_switched") {
        setConversationId(payload.conversation_id);
        setAgentStatus(payload.status);
        resetFeed(payload.messages || []);
      } else if (payload.event === "message" && payload.data) {
        upsertMessage(payload.data);
      } else if (payload.event === "status") {
        setAgentStatus(payload.status);
      } else if (payload.event === "cdp_status") {
        setCdpStatus(payload.cdp);
        if (payload.cdp && payload.cdp.ready) {
          loadModels();
          loadProjects();
        }
      } else if (payload.event === "actions") {
        renderActions(payload.actions || []);
      } else if (payload.event === "artifact_image" && payload.data) {
        appendInlineImage(payload.data);
      } else if (payload.event === "report_ready" && payload.data) {
        appendInlineReport(payload.data);
      }
    });

    ws.addEventListener("close", () => {
      setWsStatus("reconnecting");
      setTimeout(connectWs, reconnectDelay);
      reconnectDelay = Math.min(reconnectDelay * 1.5, 10000);
    });

    ws.addEventListener("error", () => {
      ws.close();
    });
  }

  function autoResize() {
    inputEl.style.height = "auto";
    inputEl.style.height = `${Math.min(inputEl.scrollHeight, 140)}px`;
  }

  inputEl.addEventListener("input", autoResize);
  inputEl.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
      ev.preventDefault();
      formEl.requestSubmit();
    }
  });

  formEl.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (isSending) return;
    const prompt = inputEl.value.trim();
    if (!prompt) return;

    isSending = true;
    sendBtn.disabled = true;
    sendBtn.textContent = "...";

    try {
      const resp = await fetch("/api/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data.ok) {
        showToast(data.error || `Failed to send (HTTP ${resp.status})`, "error");
      } else {
        inputEl.value = "";
        autoResize();
        showToast("Prompt sent to Antigravity IDE", "ok");
      }
    } catch (err) {
      showToast(`Network error: ${err.message}`, "error");
    } finally {
      isSending = false;
      sendBtn.disabled = false;
      sendBtn.textContent = "Send";
    }
  });

  connectWs();
})();
