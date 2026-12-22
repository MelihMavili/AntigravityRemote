"""ChatGPT Web provider adapter over strictly localhost CDP (127.0.0.1).

Connects to an already-open Chrome/Edge tab logged into chatgpt.com (launched
with --remote-debugging-port=9223 --remote-debugging-address=127.0.0.1, or
sharing port 9222). Reads live messages from the DOM and injects prompts
using native CDP Input.insertText — zero API keys required.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime
from typing import Any

import aiohttp

import cdp_injector
import config
from providers.base import BaseProvider, EventCallback

logger = logging.getLogger("antigravity_remote.provider.chatgpt_web")

_READ_CHATGPT_JS = """
(() => {
  const nodes = Array.from(document.querySelectorAll('[data-message-author-role]'));
  const messages = [];
  for (let i = 0; i < nodes.length; i++) {
    const el = nodes[i];
    const role = el.getAttribute('data-message-author-role');
    if (role !== 'user' && role !== 'assistant') continue;
    const text = (el.innerText || el.textContent || '').trim();
    if (!text) continue;
    messages.push({
      index: i,
      role,
      text: text.slice(0, 12000)
    });
  }
  const stopBtn = document.querySelector('button[data-testid="stop-button"], button[aria-label*="Stop" i]');
  const running = Boolean(stopBtn && stopBtn.getBoundingClientRect().width > 0);
  return { messages: messages.slice(-30), running, title: document.title || 'ChatGPT' };
})()
"""

_FOCUS_CHATGPT_INPUT_JS = """
(() => {
  const sels = [
    '#prompt-textarea',
    'div[contenteditable="true"][id="prompt-textarea"]',
    'div.ProseMirror[contenteditable="true"]',
    'textarea[data-id="root"]'
  ];
  for (const sel of sels) {
    const el = document.querySelector(sel);
    if (!el) continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    el.focus();
    const isNative = el.tagName === 'TEXTAREA' || el.tagName === 'INPUT';
    if (!isNative) {
      try { document.execCommand('selectAll', false, null); } catch (e) {}
      try { document.execCommand('delete', false, null); } catch (e) {}
    }
    return { ok: true, selector: sel, isNative };
  }
  return { ok: false, error: 'ChatGPT prompt input not found' };
})()
"""

_CLICK_CHATGPT_SEND_JS = """
(() => {
  const sels = [
    'button[data-testid="send-button"]',
    'button[aria-label*="Send" i]'
  ];
  for (const sel of sels) {
    const el = document.querySelector(sel);
    if (!el || el.disabled) continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    el.click();
    return { ok: true, selector: sel };
  }
  return { ok: false };
})()
"""


class ChatGPTWebProvider(BaseProvider):
    id = "chatgpt_web"
    display_name = "ChatGPT (Browser CDP)"
    badge_prefix = "GPT"

    def __init__(self, on_event: EventCallback) -> None:
        super().__init__(on_event)
        config.assert_localhost_only()
        self.cdp_port: int = int(os.environ.get("CHATGPT_CDP_PORT", "9223"))
        self.reachable: bool = False
        self.last_error: str | None = "Not checked yet"
        self.target_ws_url: str | None = None
        self.target_title: str = "ChatGPT"
        self.agent_status: str = "IDLE"
        self.recent_messages: list[dict[str, Any]] = []
        self._poll_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def public_health(self) -> dict[str, Any]:
        return {
            "prefix": self.badge_prefix,
            "reachable": self.reachable,
            "ready": self.reachable and bool(self.target_ws_url),
            "target_title": self.target_title,
            "input_selector": f"127.0.0.1:{self.cdp_port}",
            "error": self.last_error,
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "status": self.agent_status,
            "conversation_id": "chatgpt-web" if self.reachable else None,
            "messages": list(self.recent_messages),
        }

    def get_cached_actions(self) -> list[dict[str, Any]]:
        return []

    async def refresh_actions(self) -> list[dict[str, Any]]:
        return []

    async def click_action(
        self, label: str, index: int = 0, action_id: str | None = None
    ) -> dict[str, Any]:
        raise RuntimeError("No approval actions for ChatGPT Web")

    async def _find_chatgpt_target(self) -> dict[str, Any] | None:
        ports_to_try = [self.cdp_port]
        if config.CDP_PORT not in ports_to_try:
            ports_to_try.append(config.CDP_PORT)

        timeout = aiohttp.ClientTimeout(total=2.5)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for port in ports_to_try:
                try:
                    async with session.get(f"http://127.0.0.1:{port}/json/list") as resp:
                        if resp.status != 200:
                            continue
                        targets = await resp.json()
                        if not isinstance(targets, list):
                            continue
                        for t in targets:
                            url = str(t.get("url") or "").lower()
                            if (
                                ("chatgpt.com" in url or "chat.openai.com" in url)
                                and t.get("webSocketDebuggerUrl")
                            ):
                                return t
                except Exception:
                    continue
        return None

    async def refresh_health(self) -> dict[str, Any]:
        prev = self.public_health()
        target = await self._find_chatgpt_target()
        if target:
            self.reachable = True
            self.target_ws_url = str(target["webSocketDebuggerUrl"])
            self.target_title = str(target.get("title") or "ChatGPT")
            self.last_error = None
        else:
            self.reachable = False
            self.target_ws_url = None
            self.last_error = (
                f"No ChatGPT tab found on 127.0.0.1:{self.cdp_port} (or 9222). "
                f"Launch Chrome/Edge with --remote-debugging-port={self.cdp_port} "
                f"--remote-debugging-address=127.0.0.1 and open chatgpt.com"
            )
        curr = self.public_health()
        if curr != prev:
            await self.emit({"event": "cdp_status", "cdp": curr})
        return curr

    async def send_prompt(self, prompt_text: str) -> dict[str, Any]:
        text = prompt_text.strip()
        if not text:
            raise ValueError("Prompt text cannot be empty")
        if len(text) > config.MAX_PROMPT_LENGTH:
            raise ValueError(f"Prompt exceeds maximum length ({config.MAX_PROMPT_LENGTH} chars)")

        if not self.target_ws_url:
            await self.refresh_health()
        if not self.target_ws_url:
            raise ConnectionError(self.last_error or "ChatGPT browser tab not reachable")

        cdp_injector._assert_local_ws_url(self.target_ws_url)
        timeout = aiohttp.ClientTimeout(total=12.0)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.ws_connect(self.target_ws_url) as ws:
                cdp = cdp_injector.CDPClient(ws)
                focus_res = await cdp.evaluate(_FOCUS_CHATGPT_INPUT_JS, timeout=5.0)
                if not isinstance(focus_res, dict) or not focus_res.get("ok"):
                    raise RuntimeError(str((focus_res or {}).get("error") or "Input focus failed"))
                await cdp.send("Input.insertText", {"text": text})
                await asyncio.sleep(0.15)
                click_res = await cdp.evaluate(_CLICK_CHATGPT_SEND_JS, timeout=4.0)
                if not (isinstance(click_res, dict) and click_res.get("ok")):
                    await cdp_injector._dispatch_enter(cdp)
                return {"ok": True, "submitted_via": "chatgpt_web_cdp"}

    async def _poll_once(self) -> None:
        await self.refresh_health()
        if not self.target_ws_url:
            return
        try:
            cdp_injector._assert_local_ws_url(self.target_ws_url)
            timeout = aiohttp.ClientTimeout(total=5.0)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.ws_connect(self.target_ws_url) as ws:
                    cdp = cdp_injector.CDPClient(ws)
                    res = await cdp.evaluate(_READ_CHATGPT_JS, timeout=4.0)
                    if not isinstance(res, dict):
                        return
                    new_status = "RUNNING" if res.get("running") else "IDLE"
                    if new_status != self.agent_status:
                        self.agent_status = new_status
                        await self.emit({"event": "status", "status": new_status})

                    raw_msgs = res.get("messages") or []
                    normalized: list[dict[str, Any]] = []
                    for item in raw_msgs:
                        normalized.append(
                            {
                                "conversation_id": "chatgpt-web",
                                "step_index": item.get("index"),
                                "type": "USER_INPUT"
                                if item.get("role") == "user"
                                else "PLANNER_RESPONSE",
                                "status": new_status,
                                "created_at": "",
                                "text": str(item.get("text") or ""),
                                "tools": [],
                            }
                        )
                    if normalized != self.recent_messages:
                        old_map = {
                            (m.get("step_index"), m.get("type")): m.get("text")
                            for m in self.recent_messages
                        }
                        self.recent_messages = normalized
                        for m in normalized:
                            k = (m.get("step_index"), m.get("type"))
                            if old_map.get(k) != m.get("text"):
                                await self.emit({"event": "message", "data": m})
        except Exception as exc:
            logger.debug("ChatGPT web poll error: %s", exc)

    async def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self._poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=2.5)
            except asyncio.TimeoutError:
                pass

    async def start(self) -> None:
        self._stop_event.clear()
        self._poll_task = asyncio.create_task(self._poll_loop(), name="chatgpt-web-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._poll_task is not None:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
