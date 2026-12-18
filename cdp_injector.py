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
