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

  const renderedNodes = new Map();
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

  function isNearBottom() {
    const threshold = 90;
    return feedEl.scrollHeight - feedEl.scrollTop - feedEl.clientHeight < threshold;
  }

  function scrollToBottom() {
    feedEl.scrollTop = feedEl.scrollHeight;
    jumpBtn.classList.add("hidden");
  }

  feedEl.addEventListener("scroll", () => {
    if (isNearBottom()) {
      jumpBtn.classList.add("hidden");
    }
  });

  jumpBtn.addEventListener("click", scrollToBottom);

  function setAgentStatus(status) {
    const normalized = String(status || "IDLE").toUpperCase();
    agentBadgeTextEl.textContent = normalized;
    agentBadgeEl.className = "badge";
    if (normalized === "RUNNING") {
      agentBadgeEl.classList.add("badge-running");
    } else if (normalized === "ERROR") {
      agentBadgeEl.classList.add("badge-error");
    } else {
      agentBadgeEl.classList.add("badge-idle");
    }
  }

  function setCdpStatus(cdp) {
    cdpBadgeEl.className = "badge";
    if (cdp && cdp.ready) {
      cdpBadgeEl.classList.add("badge-ok");
      cdpBadgeEl.textContent = "CDP OK";
      cdpBadgeEl.title = `Ready (${cdp.input_selector || "selector matched"})`;
    } else if (cdp && cdp.reachable) {
      cdpBadgeEl.classList.add("badge-warn");
      cdpBadgeEl.textContent = "CDP SEL?";
      cdpBadgeEl.title = cdp.error || "CDP reachable but selectors did not match";
    } else {
      cdpBadgeEl.classList.add("badge-off");
      cdpBadgeEl.textContent = "CDP OFF";
      cdpBadgeEl.title = (cdp && cdp.error) || "CDP endpoint unreachable";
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

  function messageKey(msg) {
    if (msg.step_index !== null && msg.step_index !== undefined) {
      return `${msg.conversation_id || ""}:${msg.step_index}:${msg.type}`;
    }
    return `${msg.conversation_id || ""}:${msg.created_at || ""}:${msg.type}:${(msg.text || "").slice(0, 32)}`;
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
      roleLabel = "Antigravity";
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

    const body = document.createElement("p");
    body.className = "msg-body";
    body.textContent = msg.text || "";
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
      const prev = renderedNodes.get(key);
      prev.replaceWith(node);
    } else {
      feedEl.appendChild(node);
    }
    renderedNodes.set(key, node);

    if (shouldScroll) {
      scrollToBottom();
    } else {
      jumpBtn.classList.remove("hidden");
    }
  }

  function resetFeed(messages) {
    renderedNodes.clear();
    feedEl.innerHTML = "";
    feedEl.appendChild(emptyEl);
    if (!messages || messages.length === 0) {
      emptyEl.classList.remove("hidden");
      return;
    }
    emptyEl.classList.add("hidden");
    for (const msg of messages) {
      upsertMessage(msg, { forceScroll: true });
    }
    scrollToBottom();
  }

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
        setConversationId(payload.conversation_id);
        setAgentStatus(payload.status);
        setCdpStatus(payload.cdp);
        resetFeed(payload.messages || []);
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

  // Desktop Ctrl+Enter submits; mobile uses the Send button naturally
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
