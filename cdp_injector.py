"""CDP Message Injector (Write Engine) for Antigravity IDE.

Connects strictly to 127.0.0.1:9222 over Chrome DevTools Protocol (CDP),
discovers the active chat input using selectors from selectors.json,
inserts the prompt using native CDP Input.insertText / React-safe value
assignment, and submits it.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from urllib.parse import urlparse

import aiohttp

import config

logger = logging.getLogger("antigravity_remote.cdp")


def load_selectors() -> dict[str, Any]:
    """Load selector configuration from selectors.json."""
    with config.SELECTORS_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("selectors.json must contain a JSON object")
    return data


def _assert_local_ws_url(ws_url: str) -> None:
    """Refuse to connect to any non-localhost CDP WebSocket URL."""
    parsed = urlparse(ws_url)
    if parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise RuntimeError(
            f"Refusing non-localhost CDP WebSocket URL: {ws_url!r}"
        )


def _rank_target(target: dict[str, Any], selectors: dict[str, Any]) -> int:
    """Assign a priority score to a CDP target based on URL and title patterns."""
    score = 0
    t_type = str(target.get("type") or "").lower()
    url = str(target.get("url") or "").lower()
    title = str(target.get("title") or "").lower()

    if t_type == "page":
        score += 10
    elif t_type in {"webview", "iframe"}:
        score += 8

    for pat in selectors.get("target_url_patterns", []):
        if str(pat).lower() in url:
            score += 5
    for pat in selectors.get("target_title_patterns", []):
        if str(pat).lower() in title:
            score += 5
    if "devtools://" in url:
        score -= 50
    return score


class CDPClient:
    """Minimal async Chrome DevTools Protocol client over aiohttp WebSocket."""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self._ws = ws
        self._next_id = 1

    async def send(
        self, method: str, params: dict[str, Any] | None = None, timeout: float = 8.0
    ) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"id": req_id, "method": method}
        if params is not None:
            payload["params"] = params

        await self._ws.send_json(payload)

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError(f"CDP command {method} timed out")
            msg = await self._ws.receive(timeout=remaining)
            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                if data.get("id") == req_id:
                    if "error" in data:
                        raise RuntimeError(
                            f"CDP error for {method}: {data['error']}"
                        )
                    return data.get("result", {})
            elif msg.type in (
                aiohttp.WSMsgType.CLOSED,
                aiohttp.WSMsgType.ERROR,
            ):
                raise ConnectionError(f"CDP WebSocket closed during {method}")

    async def evaluate(self, expression: str, timeout: float = 8.0) -> Any:
        result = await self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
            timeout=timeout,
        )
        if "exceptionDetails" in result:
            raise RuntimeError(
                f"JS exception in CDP evaluate: {result['exceptionDetails']}"
            )
        return result.get("result", {}).get("value")


async def list_cdp_targets(timeout: float = 3.0) -> list[dict[str, Any]]:
    """Fetch debuggable targets from 127.0.0.1:9222."""
    config.assert_localhost_only()
    base = f"http://{config.CDP_HOST}:{config.CDP_PORT}"
    client_timeout = aiohttp.ClientTimeout(total=timeout)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        for endpoint in ("/json/list", "/json"):
            try:
                async with session.get(f"{base}{endpoint}") as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if isinstance(data, list):
                            return [
                                t
                                for t in data
                                if isinstance(t, dict) and t.get("webSocketDebuggerUrl")
                            ]
            except (aiohttp.ClientError, asyncio.TimeoutError):
                continue
    return []


def _build_probe_js(
    input_selectors: list[str],
    submit_selectors: list[str],
    search_iframes: bool,
) -> str:
    """JS snippet that checks whether any configured input/submit selector is visible."""
    cfg_json = json.dumps(
        {
            "inputs": input_selectors,
            "submits": submit_selectors,
            "searchIframes": search_iframes,
        }
    )
    return f"""
(() => {{
  const cfg = {cfg_json};
  function collectDocs(rootDoc) {{
    const docs = [rootDoc];
    if (!cfg.searchIframes) return docs;
    const queue = [rootDoc];
    while (queue.length > 0) {{
      const d = queue.shift();
      let frames = [];
      try {{ frames = Array.from(d.querySelectorAll('iframe')); }} catch (e) {{}}
      for (const f of frames) {{
        try {{
          if (f.contentDocument && !docs.includes(f.contentDocument)) {{
            docs.push(f.contentDocument);
            queue.push(f.contentDocument);
          }}
        }} catch (e) {{}}
      }}
    }}
    return docs;
  }}

  function isVisible(el) {{
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = el.ownerDocument.defaultView.getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none';
  }}

  const docs = collectDocs(document);
  let matchedInput = null;
  let inputKind = null;
  let matchedSubmit = null;

  for (const sel of cfg.inputs) {{
    for (const d of docs) {{
      let el = null;
      try {{ el = d.querySelector(sel); }} catch (e) {{}}
      if (el && isVisible(el)) {{
        matchedInput = sel;
        inputKind = (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') ? 'input' : 'contenteditable';
        break;
      }}
    }}
    if (matchedInput) break;
  }}

  for (const sel of cfg.submits) {{
    for (const d of docs) {{
      let el = null;
      try {{ el = d.querySelector(sel); }} catch (e) {{}}
      if (el && isVisible(el)) {{
        matchedSubmit = sel;
        break;
      }}
    }}
    if (matchedSubmit) break;
  }}

  return {{
    matchedInput,
    inputKind,
    matchedSubmit,
    docsScanned: docs.length
  }};
}})()
"""


def _build_focus_and_clear_js(
    input_selector: str, search_iframes: bool, text: str | None = None
) -> str:
    """Focus the matched input element; for native textarea/input also set value."""
    cfg_json = json.dumps(
        {
            "selector": input_selector,
            "searchIframes": search_iframes,
            "text": text,
        }
    )
    return f"""
(() => {{
  const cfg = {cfg_json};
  function collectDocs(rootDoc) {{
    const docs = [rootDoc];
    if (!cfg.searchIframes) return docs;
    const queue = [rootDoc];
    while (queue.length > 0) {{
      const d = queue.shift();
      let frames = [];
      try {{ frames = Array.from(d.querySelectorAll('iframe')); }} catch (e) {{}}
      for (const f of frames) {{
        try {{
          if (f.contentDocument && !docs.includes(f.contentDocument)) {{
            docs.push(f.contentDocument);
            queue.push(f.contentDocument);
          }}
        }} catch (e) {{}}
      }}
    }}
    return docs;
  }}

  function isVisible(el) {{
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = el.ownerDocument.defaultView.getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none';
  }}

  for (const d of collectDocs(document)) {{
    let el = null;
    try {{ el = d.querySelector(cfg.selector); }} catch (e) {{}}
    if (!el || !isVisible(el)) continue;

    el.focus();
    const isNative = el.tagName === 'TEXTAREA' || el.tagName === 'INPUT';
    if (isNative && cfg.text !== null) {{
      const proto = el.tagName === 'TEXTAREA'
        ? d.defaultView.HTMLTextAreaElement.prototype
        : d.defaultView.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) {{
        setter.call(el, cfg.text);
      }} else {{
        el.value = cfg.text;
      }}
      el.dispatchEvent(new Event('input', {{ bubbles: true }}));
      el.dispatchEvent(new Event('change', {{ bubbles: true }}));
      return {{ ok: true, mode: 'native_setter' }};
    }}

    if (!isNative) {{
      try {{ d.execCommand('selectAll', false, null); }} catch (e) {{}}
      try {{ d.execCommand('delete', false, null); }} catch (e) {{}}
      return {{ ok: true, mode: 'contenteditable_focused' }};
    }}
    return {{ ok: true, mode: 'native_focused' }};
  }}
  return {{ ok: false, error: 'Input element not found or not visible' }};
}})()
"""


def _build_click_submit_js(submit_selector: str, search_iframes: bool) -> str:
    cfg_json = json.dumps(
        {"selector": submit_selector, "searchIframes": search_iframes}
    )
    return f"""
(() => {{
  const cfg = {cfg_json};
  function collectDocs(rootDoc) {{
    const docs = [rootDoc];
    if (!cfg.searchIframes) return docs;
    const queue = [rootDoc];
    while (queue.length > 0) {{
      const d = queue.shift();
      let frames = [];
      try {{ frames = Array.from(d.querySelectorAll('iframe')); }} catch (e) {{}}
      for (const f of frames) {{
        try {{
          if (f.contentDocument && !docs.includes(f.contentDocument)) {{
            docs.push(f.contentDocument);
            queue.push(f.contentDocument);
          }}
        }} catch (e) {{}}
      }}
    }}
    return docs;
  }}
  function isVisible(el) {{
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = el.ownerDocument.defaultView.getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none';
  }}

  for (const d of collectDocs(document)) {{
    let el = null;
    try {{ el = d.querySelector(cfg.selector); }} catch (e) {{}}
    if (!el || !isVisible(el)) continue;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') {{
      return {{ ok: false, reason: 'disabled' }};
    }}
    el.click();
    return {{ ok: true }};
  }}
  return {{ ok: false, reason: 'not_found' }};
}})()
"""


async def check_cdp_health(timeout: float = 3.0) -> dict[str, Any]:
    """Check if CDP is reachable and whether selectors.json matches a live target."""
    config.assert_localhost_only()
    try:
        selectors = load_selectors()
    except Exception as exc:
        return {
            "reachable": False,
            "targets_count": 0,
            "matched_target": None,
            "matched_input_selector": None,
            "matched_submit_selector": None,
            "error": f"Failed to load selectors.json: {exc}",
        }

    targets = await list_cdp_targets(timeout=timeout)
    if not targets:
        return {
            "reachable": False,
            "targets_count": 0,
            "matched_target": None,
            "matched_input_selector": None,
            "matched_submit_selector": None,
            "error": f"CDP endpoint http://{config.CDP_HOST}:{config.CDP_PORT} is not reachable",
        }

    ranked = sorted(
        targets, key=lambda t: _rank_target(t, selectors), reverse=True
    )
    probe_js = _build_probe_js(
        selectors.get("chat_input", []),
        selectors.get("submit_button", []),
        bool(selectors.get("search_iframes", True)),
    )

    client_timeout = aiohttp.ClientTimeout(total=timeout + 2.0)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        for target in ranked:
            ws_url = str(target.get("webSocketDebuggerUrl") or "")
            if not ws_url:
                continue
            try:
                _assert_local_ws_url(ws_url)
                async with session.ws_connect(ws_url) as ws:
                    cdp = CDPClient(ws)
                    res = await cdp.evaluate(probe_js, timeout=timeout)
                    if isinstance(res, dict) and res.get("matchedInput"):
                        return {
                            "reachable": True,
                            "targets_count": len(targets),
                            "matched_target": {
                                "id": target.get("id"),
                                "title": target.get("title"),
                                "url": target.get("url"),
                                "ws_url": ws_url,
                            },
                            "matched_input_selector": res.get("matchedInput"),
                            "matched_input_kind": res.get("inputKind"),
                            "matched_submit_selector": res.get("matchedSubmit"),
                            "error": None,
                        }
            except Exception as exc:
                logger.debug("Probe failed on target %s: %s", target.get("title"), exc)
                continue

    return {
        "reachable": True,
        "targets_count": len(targets),
        "matched_target": None,
        "matched_input_selector": None,
        "matched_submit_selector": None,
        "error": "CDP is reachable, but no target matched selectors.json chat_input",
    }


async def send_prompt(prompt_text: str) -> dict[str, Any]:
    """Inject prompt_text into the active Antigravity IDE chat input and submit."""
    config.assert_localhost_only()
    text = prompt_text.strip()
    if not text:
        raise ValueError("Prompt text cannot be empty")
    if len(text) > config.MAX_PROMPT_LENGTH:
        raise ValueError(
            f"Prompt exceeds maximum length ({config.MAX_PROMPT_LENGTH} chars)"
        )

    selectors = load_selectors()
    health = await check_cdp_health(timeout=4.0)
    if not health.get("reachable"):
        raise ConnectionError(health.get("error") or "CDP endpoint unreachable")

    matched_target = health.get("matched_target")
    input_sel = health.get("matched_input_selector")
    input_kind = health.get("matched_input_kind")
    submit_sel = health.get("matched_submit_selector")
    if not matched_target or not input_sel:
        raise RuntimeError(
            health.get("error")
            or "No matching chat input found. Run inspect_cdp.py to update selectors.json."
        )

    ws_url = str(matched_target["ws_url"])
    _assert_local_ws_url(ws_url)
    search_iframes = bool(selectors.get("search_iframes", True))
    submit_mode = str(selectors.get("submit_mode", "button_or_enter")).lower()

    client_timeout = aiohttp.ClientTimeout(total=15.0)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        async with session.ws_connect(ws_url) as ws:
            cdp = CDPClient(ws)

            if input_kind == "input":
                focus_res = await cdp.evaluate(
                    _build_focus_and_clear_js(input_sel, search_iframes, text=text)
                )
                if not isinstance(focus_res, dict) or not focus_res.get("ok"):
                    raise RuntimeError(f"Failed to fill input: {focus_res}")
            else:
                focus_res = await cdp.evaluate(
                    _build_focus_and_clear_js(input_sel, search_iframes, text=None)
                )
                if not isinstance(focus_res, dict) or not focus_res.get("ok"):
                    raise RuntimeError(f"Failed to focus input: {focus_res}")
                await cdp.send("Input.insertText", {"text": text})

            await asyncio.sleep(0.12)

            submitted_via = "enter"
            if submit_mode in {"button", "button_or_enter"} and submit_sel:
                click_res = await cdp.evaluate(
                    _build_click_submit_js(submit_sel, search_iframes)
                )
                if isinstance(click_res, dict) and click_res.get("ok"):
                    submitted_via = f"button ({submit_sel})"
                elif submit_mode == "button":
                    raise RuntimeError(
                        f"Configured submit button could not be clicked: {click_res}"
                    )
                else:
                    await _dispatch_enter(cdp)
                    submitted_via = "enter (fallback)"
            else:
                await _dispatch_enter(cdp)

            return {
                "ok": True,
                "target_title": matched_target.get("title"),
                "input_selector": input_sel,
                "submitted_via": submitted_via,
            }


async def _dispatch_enter(cdp: CDPClient) -> None:
    """Send Enter key press via CDP Input.dispatchKeyEvent."""
    for event_type in ("rawKeyDown", "keyUp"):
        await cdp.send(
            "Input.dispatchKeyEvent",
            {
                "type": event_type,
                "key": "Enter",
                "code": "Enter",
                "windowsVirtualKeyCode": 13,
                "nativeVirtualKeyCode": 13,
            },
        )


def _build_scan_actions_js(
    selectors: dict[str, Any], *, dialogs_only: bool = False
) -> str:
    """JS snippet that scans for pending approval/reject buttons (including Shadow DOM)."""
    controls = selectors.get("approval_controls") or {}
    cfg_json = json.dumps(
        {
            "searchIframes": bool(selectors.get("search_iframes", True)),
            "dialogsOnly": dialogs_only,
            "dialogSelectors": controls.get("workbench_dialog_selectors")
            or ["[role='dialog']", "[role='alertdialog']", ".monaco-dialog-box"],
            "buttonSelectors": controls.get("button_selectors") or ["button", "[role='button']"],
            "approveKeywords": [str(k).lower() for k in controls.get("approve_keywords") or []],
            "rejectKeywords": [str(k).lower() for k in controls.get("reject_keywords") or []],
            "ignoreLabels": [str(k).lower() for k in controls.get("ignore_labels") or []],
            "submitSelectors": selectors.get("submit_button") or [],
        }
    )
    return f"""
(() => {{
  const cfg = {cfg_json};
  function collectRoots(rootDoc) {{
    const roots = [rootDoc];
    const queue = [rootDoc];
    while (queue.length > 0) {{
      const node = queue.shift();
      if (cfg.searchIframes && node.querySelectorAll) {{
        let frames = [];
        try {{ frames = Array.from(node.querySelectorAll('iframe')); }} catch (e) {{}}
        for (const f of frames) {{
          try {{
            if (f.contentDocument && !roots.includes(f.contentDocument)) {{
              roots.push(f.contentDocument);
              queue.push(f.contentDocument);
            }}
          }} catch (e) {{}}
        }}
      }}
      if (node.querySelectorAll) {{
        let all = [];
        try {{ all = Array.from(node.querySelectorAll('*')); }} catch (e) {{}}
        for (const el of all) {{
          if (el.shadowRoot && !roots.includes(el.shadowRoot)) {{
            roots.push(el.shadowRoot);
            queue.push(el.shadowRoot);
          }}
        }}
      }}
    }}
    return roots;
  }}

  function isVisible(el) {{
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const win = (el.ownerDocument && el.ownerDocument.defaultView) || window;
    const style = win.getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none' && parseFloat(style.opacity || '1') > 0;
  }}

  function normalizeLabel(raw) {{
    return raw
      .replace(/[\\u21b5\\u23ce\\u2318\\u2325\\u21e7\\u2303]/g, ' ')
      .replace(/\\b(alt|ctrl|cmd|shift|enter|return|esc)\\b(\\s*\\+\\s*(alt|ctrl|cmd|shift|enter|return|esc))*/gi, ' ')
      .replace(/\\s+/g, ' ')
      .trim()
      .toLowerCase();
  }}

  function matchesKeyword(norm, keywords) {{
    for (const kw of keywords) {{
      if (norm === kw || norm.startsWith(kw + ' ') || norm.startsWith(kw + '(')) {{
        return true;
      }}
      if (kw.includes(' ') && norm.includes(kw)) {{
        return true;
      }}
    }}
    return false;
  }}

  function isSubmitButton(el) {{
    for (const sel of cfg.submitSelectors) {{
      try {{ if (el.matches(sel)) return true; }} catch (e) {{}}
    }}
    return false;
  }}

  const results = [];
  const selQuery = cfg.buttonSelectors.join(', ');
  const dialogQuery = cfg.dialogSelectors.join(', ');

  for (const root of collectRoots(document)) {{
    let scopes = [root];
    if (cfg.dialogsOnly) {{
      try {{ scopes = Array.from(root.querySelectorAll(dialogQuery)); }} catch (e) {{ scopes = []; }}
    }}
    for (const scope of scopes) {{
      let els = [];
      try {{ els = Array.from(scope.querySelectorAll(selQuery)); }} catch (e) {{}}
      for (const el of els) {{
        if (!isVisible(el)) continue;
        if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
        if (isSubmitButton(el)) continue;

        const rawText = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
        const aria = (el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
        const label = rawText || aria;
        if (!label || label.length > 32 || label.split(' ').length > 4) continue;

        const norm = normalizeLabel(label);
        if (!norm || cfg.ignoreLabels.includes(norm) || cfg.ignoreLabels.includes(label.toLowerCase())) continue;

        let kind = null;
        if (matchesKeyword(norm, cfg.approveKeywords)) kind = 'approve';
        else if (matchesKeyword(norm, cfg.rejectKeywords)) kind = 'reject';
        if (!kind) continue;

        let container = el.parentElement;
        for (let depth = 0; depth < 5 && container && container.parentElement; depth++) {{
          const cText = (container.innerText || '').trim();
          if (cText.length > label.length + 12 && cText.length < 1000) break;
          container = container.parentElement;
        }}
        const context = container
          ? (container.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 280)
          : '';

        results.push({{
          index: results.length,
          label,
          kind,
          context,
          testId: el.getAttribute('data-testid') || null
        }});
      }}
    }}
  }}
  return results;
}})()
"""


def _build_click_action_js(
    selectors: dict[str, Any],
    target_label: str,
    target_index: int,
    *,
    dialogs_only: bool = False,
) -> str:
    controls = selectors.get("approval_controls") or {}
    cfg_json = json.dumps(
        {
            "searchIframes": bool(selectors.get("search_iframes", True)),
            "dialogsOnly": dialogs_only,
            "dialogSelectors": controls.get("workbench_dialog_selectors")
            or ["[role='dialog']", "[role='alertdialog']", ".monaco-dialog-box"],
            "buttonSelectors": controls.get("button_selectors") or ["button", "[role='button']"],
            "approveKeywords": [str(k).lower() for k in controls.get("approve_keywords") or []],
            "rejectKeywords": [str(k).lower() for k in controls.get("reject_keywords") or []],
            "ignoreLabels": [str(k).lower() for k in controls.get("ignore_labels") or []],
            "submitSelectors": selectors.get("submit_button") or [],
            "targetLabel": target_label.strip().lower(),
            "targetIndex": target_index,
        }
    )
    return f"""
(() => {{
  const cfg = {cfg_json};
  function collectRoots(rootDoc) {{
    const roots = [rootDoc];
    const queue = [rootDoc];
    while (queue.length > 0) {{
      const node = queue.shift();
      if (cfg.searchIframes && node.querySelectorAll) {{
        let frames = [];
        try {{ frames = Array.from(node.querySelectorAll('iframe')); }} catch (e) {{}}
        for (const f of frames) {{
          try {{
            if (f.contentDocument && !roots.includes(f.contentDocument)) {{
              roots.push(f.contentDocument);
              queue.push(f.contentDocument);
            }}
          }} catch (e) {{}}
        }}
      }}
      if (node.querySelectorAll) {{
        let all = [];
        try {{ all = Array.from(node.querySelectorAll('*')); }} catch (e) {{}}
        for (const el of all) {{
          if (el.shadowRoot && !roots.includes(el.shadowRoot)) {{
            roots.push(el.shadowRoot);
            queue.push(el.shadowRoot);
          }}
        }}
      }}
    }}
    return roots;
  }}
  function isVisible(el) {{
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const win = (el.ownerDocument && el.ownerDocument.defaultView) || window;
    const style = win.getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none' && parseFloat(style.opacity || '1') > 0;
  }}
  function normalizeLabel(raw) {{
    return raw
      .replace(/[\\u21b5\\u23ce\\u2318\\u2325\\u21e7\\u2303]/g, ' ')
      .replace(/\\b(alt|ctrl|cmd|shift|enter|return|esc)\\b(\\s*\\+\\s*(alt|ctrl|cmd|shift|enter|return|esc))*/gi, ' ')
      .replace(/\\s+/g, ' ')
      .trim()
      .toLowerCase();
  }}
  function matchesKeyword(norm, keywords) {{
    for (const kw of keywords) {{
      if (norm === kw || norm.startsWith(kw + ' ') || norm.startsWith(kw + '(')) return true;
      if (kw.includes(' ') && norm.includes(kw)) return true;
    }}
    return false;
  }}
  function isSubmitButton(el) {{
    for (const sel of cfg.submitSelectors) {{
      try {{ if (el.matches(sel)) return true; }} catch (e) {{}}
    }}
    return false;
  }}

  const selQuery = cfg.buttonSelectors.join(', ');
  const dialogQuery = cfg.dialogSelectors.join(', ');
  const matchedList = [];

  for (const root of collectRoots(document)) {{
    let scopes = [root];
    if (cfg.dialogsOnly) {{
      try {{ scopes = Array.from(root.querySelectorAll(dialogQuery)); }} catch (e) {{ scopes = []; }}
    }}
    for (const scope of scopes) {{
      let els = [];
      try {{ els = Array.from(scope.querySelectorAll(selQuery)); }} catch (e) {{}}
      for (const el of els) {{
        if (!isVisible(el)) continue;
        if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
        if (isSubmitButton(el)) continue;
        const rawText = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
        const aria = (el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
        const label = rawText || aria;
        if (!label || label.length > 32 || label.split(' ').length > 4) continue;
        const norm = normalizeLabel(label);
        if (!norm || cfg.ignoreLabels.includes(norm) || cfg.ignoreLabels.includes(label.toLowerCase())) continue;
        if (!matchesKeyword(norm, cfg.approveKeywords) && !matchesKeyword(norm, cfg.rejectKeywords)) continue;
        matchedList.push({{ el, label, lower: label.toLowerCase(), norm }});
      }}
    }}
  }}

  let chosen = null;
  if (
    cfg.targetIndex >= 0 &&
    cfg.targetIndex < matchedList.length &&
    matchedList[cfg.targetIndex].lower === cfg.targetLabel
  ) {{
    chosen = matchedList[cfg.targetIndex];
  }} else {{
    chosen =
      matchedList.find(item => item.lower === cfg.targetLabel) ||
      matchedList.find(item => item.norm === normalizeLabel(cfg.targetLabel)) ||
      null;
  }}

  if (!chosen) {{
    return {{ ok: false, error: 'Action button is no longer visible' }};
  }}
  chosen.el.scrollIntoView({{ block: 'center' }});
  chosen.el.click();
  return {{ ok: true, clicked: chosen.label }};
}})()
"""


async def get_pending_actions(timeout: float = 3.0) -> list[dict[str, Any]]:
    """Return currently visible approval/reject action buttons across chat and workbench dialogs."""
    config.assert_localhost_only()
    health = await check_cdp_health(timeout=timeout)
    if not health.get("reachable"):
        return []

    selectors = load_selectors()
    targets = await list_cdp_targets(timeout=timeout)
    matched_target = health.get("matched_target")
    matched_ws = str(matched_target["ws_url"]) if matched_target else ""

    scan_plan: list[tuple[str, bool]] = []
    if matched_ws:
        scan_plan.append((matched_ws, False))
    for t in targets:
        ws_url = str(t.get("webSocketDebuggerUrl") or "")
        url = str(t.get("url") or "")
        if not ws_url or ws_url == matched_ws or "devtools://" in url:
            continue
        is_workbench = t.get("type") == "page" or "workbench" in url.lower()
        scan_plan.append((ws_url, is_workbench))

    all_actions: list[dict[str, Any]] = []
    client_timeout = aiohttp.ClientTimeout(total=timeout + 2.0)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        for ws_url, dialogs_only in scan_plan:
            try:
                _assert_local_ws_url(ws_url)
                scan_js = _build_scan_actions_js(selectors, dialogs_only=dialogs_only)
                async with session.ws_connect(ws_url) as ws:
                    cdp = CDPClient(ws)
                    res = await cdp.evaluate(scan_js, timeout=timeout)
                    if isinstance(res, list):
                        for item in res:
                            if isinstance(item, dict):
                                item["source"] = "workbench" if dialogs_only else "chat"
                                all_actions.append(item)
            except Exception as exc:
                logger.debug("Action scan skipped on target: %s", exc)
    return all_actions


async def click_action_button(label: str, index: int = 0) -> dict[str, Any]:
    """Click a visible approval/reject button in the active chat or workbench dialog."""
    config.assert_localhost_only()
    if not label.strip():
        raise ValueError("Button label cannot be empty")

    health = await check_cdp_health(timeout=4.0)
    if not health.get("reachable"):
        raise ConnectionError(health.get("error") or "CDP endpoint unreachable")

    selectors = load_selectors()
    targets = await list_cdp_targets(timeout=3.0)
    matched_target = health.get("matched_target")
    matched_ws = str(matched_target["ws_url"]) if matched_target else ""

    click_plan: list[tuple[str, bool]] = []
    if matched_ws:
        click_plan.append((matched_ws, False))
    for t in targets:
        ws_url = str(t.get("webSocketDebuggerUrl") or "")
        url = str(t.get("url") or "")
        if not ws_url or ws_url == matched_ws or "devtools://" in url:
            continue
        is_workbench = t.get("type") == "page" or "workbench" in url.lower()
        click_plan.append((ws_url, is_workbench))

    client_timeout = aiohttp.ClientTimeout(total=10.0)
    last_error = "Action button is no longer visible"
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        for ws_url, dialogs_only in click_plan:
            try:
                _assert_local_ws_url(ws_url)
                click_js = _build_click_action_js(
                    selectors, label, index, dialogs_only=dialogs_only
                )
                async with session.ws_connect(ws_url) as ws:
                    cdp = CDPClient(ws)
                    res = await cdp.evaluate(click_js, timeout=5.0)
                    if isinstance(res, dict) and res.get("ok"):
                        return res
                    if isinstance(res, dict) and res.get("error"):
                        last_error = str(res["error"])
            except Exception as exc:
                last_error = str(exc)
    raise RuntimeError(last_error)


async def capture_screenshot(scope: str = "ide", timeout: float = 8.0) -> bytes:
    """Capture a PNG screenshot from the live Antigravity IDE over CDP.

    scope='ide' captures the main workbench window; scope='chat' captures the chat iframe.
    """
    config.assert_localhost_only()
    targets = await list_cdp_targets(timeout=3.0)
    if not targets:
        raise ConnectionError(
            f"CDP endpoint http://{config.CDP_HOST}:{config.CDP_PORT} is not reachable"
        )

    chosen: dict[str, Any] | None = None
    if scope == "chat":
        health = await check_cdp_health(timeout=3.0)
        chosen = health.get("matched_target")
    if chosen is None:
        # Prefer the main top-level Electron page (workbench)
        for t in targets:
            if t.get("type") == "page" and "devtools://" not in str(t.get("url") or ""):
                chosen = t
                break
    if chosen is None:
        chosen = targets[0]

    ws_url = str(chosen.get("webSocketDebuggerUrl") or chosen.get("ws_url") or "")
    _assert_local_ws_url(ws_url)

    import base64

    client_timeout = aiohttp.ClientTimeout(total=timeout + 3.0)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        async with session.ws_connect(ws_url) as ws:
            cdp = CDPClient(ws)
            res = await cdp.send(
                "Page.captureScreenshot",
                {"format": "png", "fromSurface": True},
                timeout=timeout,
            )
            data_b64 = res.get("data")
            if not data_b64:
                raise RuntimeError("CDP Page.captureScreenshot returned no image data")
            return base64.b64decode(data_b64)


async def list_antigravity_workspaces(timeout: float = 3.0) -> list[dict[str, str]]:
    """List open Antigravity IDE workspaces discovered from CDP chat iframe URLs."""
    from urllib.parse import parse_qs, unquote

    targets = await list_cdp_targets(timeout=timeout)
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for t in targets:
        url = str(t.get("url") or "")
        if "hostVariant=antigravity-ide" not in url and "extensionView=true" not in url:
            continue
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        ws_uri = unquote((qs.get("workspaceUri") or [""])[0])
        if ws_uri.startswith("file:///"):
            ws_path = unquote(ws_uri[8:])
        elif ws_uri.startswith("file://"):
            ws_path = unquote(ws_uri[7:])
        else:
            ws_path = ws_uri
        # Extract /c/<conv_id> if present
        conv_id = ""
        if "/c/" in parsed.path:
            conv_id = parsed.path.split("/c/", 1)[1].split("/", 1)[0]
        if ws_path and ws_path not in seen:
            seen.add(ws_path)
            short = ws_path.rstrip("/\\").split("/")[-1].split("\\")[-1] or ws_path
            found.append(
                {
                    "path": ws_path,
                    "label": f"{short} ({ws_path})",
                    "conversation_id": conv_id,
                }
            )
    return found


_READ_MODEL_TRIGGER_JS = """
(() => {
  const el = document.querySelector('[data-testid="model-selector-trigger"]');
  if (!el) return { found: false, current: '' };
  return { found: true, current: (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim() };
})()
"""

_OPEN_AND_LIST_MODELS_JS = """
(async () => {
  const trigger = document.querySelector('[data-testid="model-selector-trigger"]');
  if (!trigger) return { ok: false, current: '', currentEffort: '', models: [] };
  const currentRaw = (trigger.innerText || trigger.textContent || '').replace(/\\s+/g, ' ').trim();
  const effortMatch = currentRaw.match(/\\b(Extra High|XHigh|High|Medium|Low)\\b/i);
  const currentEffort = effortMatch ? effortMatch[1] : '';
  const currentModel = currentRaw.replace(/\\b(Extra High|XHigh|High|Medium|Low)\\b/gi, '').replace(/\\s+/g, ' ').trim();

  trigger.click();
  await new Promise(r => setTimeout(r, 200));
  const models = [];
  const seen = new Set();
  const rows = document.querySelectorAll('[data-testid="model-selector-effort-group-row"], [data-testid="model-selector-orchestrator"]');
  for (const el of rows) {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    const isOrch = el.getAttribute('data-testid') === 'model-selector-orchestrator';
    const rawFirst = (el.innerText || el.textContent || '').split('\\n')[0].replace(/\\s+/g, ' ').trim();
    const cleanName = isOrch
      ? 'Orchestrator'
      : rawFirst.replace(/\\b(Extra High|XHigh|High|Medium|Low|New)\\b/gi, '').replace(/\\s+/g, ' ').trim();
    if (!cleanName || seen.has(cleanName)) continue;
    seen.add(cleanName);
    models.push({ id: cleanName, label: cleanName, has_effort: !isOrch });
  }
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }));
  return { ok: true, current: currentModel, currentEffort, models };
})()
"""


def _build_select_model_js(model_label: str, effort: str = "") -> str:
    cfg_json = json.dumps(
        {
            "wantedModel": model_label.strip().lower(),
            "wantedEffort": effort.strip().lower(),
        }
    )
    return f"""
(async () => {{
  const cfg = {cfg_json};
  const trigger = document.querySelector('[data-testid="model-selector-trigger"]');
  if (!trigger) return {{ ok: false, error: 'Model selector button not found' }};
  trigger.click();
  await new Promise(r => setTimeout(r, 220));

  const rows = Array.from(document.querySelectorAll('[data-testid="model-selector-effort-group-row"], [data-testid="model-selector-orchestrator"]'));
  let targetRow = null;
  let isOrch = false;
  for (const el of rows) {{
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    const orch = el.getAttribute('data-testid') === 'model-selector-orchestrator';
    const firstLine = (el.innerText || el.textContent || '').split('\\n')[0].replace(/\\s+/g, ' ').trim();
    const clean = orch
      ? 'orchestrator'
      : firstLine.replace(/\\b(Extra High|XHigh|High|Medium|Low|New)\\b/gi, '').replace(/\\s+/g, ' ').trim().toLowerCase();
    if (clean === cfg.wantedModel || clean.includes(cfg.wantedModel)) {{
      targetRow = el;
      isOrch = orch;
      break;
    }}
  }}

  if (!targetRow) {{
    document.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Escape', code: 'Escape', bubbles: true }}));
    return {{ ok: false, error: 'Model option not found in menu' }};
  }}

  if (isOrch || !cfg.wantedEffort) {{
    targetRow.click();
    await new Promise(r => setTimeout(r, 120));
    const after = (trigger.innerText || '').replace(/\\s+/g, ' ').trim();
    return {{ ok: true, selected: after || cfg.wantedModel }};
  }}

  // Hover model row to open its effort submenu (Low / Medium / High / Extra High)
  const rect = targetRow.getBoundingClientRect();
  for (const ev of ['pointerenter', 'pointermove', 'mouseenter', 'mousemove', 'focus']) {{
    targetRow.dispatchEvent(new MouseEvent(ev, {{ bubbles: true, clientX: rect.x + 20, clientY: rect.y + 10 }}));
  }}
  await new Promise(r => setTimeout(r, 280));

  const menus = Array.from(document.querySelectorAll('[role="menu"]'));
  const subMenu = menus.length > 1 ? menus[menus.length - 1] : document;
  const effItems = Array.from(subMenu.querySelectorAll('[role="menuitem"], [role="menuitemradio"], [role="option"], button'));
  let clickedEffort = false;
  for (const item of effItems) {{
    const r = item.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    const txt = (item.innerText || item.textContent || '').replace(/\\s+/g, ' ').trim().toLowerCase();
    const normWanted = cfg.wantedEffort === 'xhigh' ? 'extra high' : cfg.wantedEffort;
    if (txt === normWanted || txt === cfg.wantedEffort) {{
      item.click();
      clickedEffort = true;
      break;
    }}
  }}
  if (!clickedEffort) {{
    targetRow.click();
  }}
  await new Promise(r => setTimeout(r, 150));
  const after = (trigger.innerText || '').replace(/\\s+/g, ' ').trim();
  return {{ ok: true, selected: after || cfg.wantedModel, effortApplied: clickedEffort }};
}})()
"""


async def list_antigravity_models(timeout: float = 4.0) -> tuple[str, str, list[dict[str, Any]]]:
    """Return (current_model, current_effort, models) from the live Antigravity IDE chat."""
    health = await check_cdp_health(timeout=timeout)
    mt = health.get("matched_target")
    if not health.get("reachable") or not mt:
        return "", "", []
    ws_url = str(mt["ws_url"])
    _assert_local_ws_url(ws_url)
    client_timeout = aiohttp.ClientTimeout(total=timeout + 3.0)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        async with session.ws_connect(ws_url) as ws:
            cdp = CDPClient(ws)
            res = await cdp.evaluate(_OPEN_AND_LIST_MODELS_JS, timeout=timeout)
            if not isinstance(res, dict) or not res.get("ok"):
                return "", "", []
            current = str(res.get("current") or "")
            current_effort = str(res.get("currentEffort") or "")
            models = list(res.get("models") or [])
            return current, current_effort, models


async def select_antigravity_model(
    model_label: str, effort: str = "", timeout: float = 5.0
) -> str:
    """Select a model (and optional effort level) in Antigravity IDE over CDP."""
    health = await check_cdp_health(timeout=timeout)
    mt = health.get("matched_target")
    if not health.get("reachable") or not mt:
        raise ConnectionError("Antigravity IDE CDP is not reachable")
    ws_url = str(mt["ws_url"])
    _assert_local_ws_url(ws_url)
    client_timeout = aiohttp.ClientTimeout(total=timeout + 3.0)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        async with session.ws_connect(ws_url) as ws:
            cdp = CDPClient(ws)
            res = await cdp.evaluate(
                _build_select_model_js(model_label, effort=effort), timeout=timeout
            )
            if not isinstance(res, dict) or not res.get("ok"):
                raise RuntimeError(str((res or {}).get("error") or "Failed to switch model"))
            return str(res.get("selected") or model_label)
