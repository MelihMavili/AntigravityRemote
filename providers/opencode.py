"""OpenCode provider adapter (strictly localhost 127.0.0.1:4096 REST + SSE).

Connects to a locally running `opencode serve --hostname 127.0.0.1 --port 4096`
instance. Supports live SSE event streaming (/event), session discovery/creation,
asynchronous prompt dispatch (/session/{id}/prompt_async), and interactive
permission replies (Allow once / Allow always / Reject).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

import aiohttp

import config
from providers.base import BaseProvider, EventCallback

logger = logging.getLogger("antigravity_remote.provider.opencode")


def _unwrap_data(payload: Any) -> Any:
    """Unwrap OpenCode v2 {'data': ...} envelope while preserving v1 bare payloads."""
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def _extract_message_text(parts: Any) -> tuple[str, list[str]]:
    """Extract display text and tool names from OpenCode message parts."""
    if not isinstance(parts, list):
        return "", []
    text_chunks: list[str] = []
    tools: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        ptype = str(part.get("type") or "").lower()
        if ptype == "text":
            t = str(part.get("text") or "").strip()
            if t:
                text_chunks.append(t)
        elif ptype in {"tool", "tool-invocation", "tool_use", "tool-call"}:
            name = (
                part.get("tool")
                or part.get("name")
                or (part.get("state") or {}).get("title")
                or "tool"
            )
            tools.append(str(name))
    return "\n".join(text_chunks).strip(), tools


def _normalize_opencode_message(raw: dict[str, Any], session_id: str) -> dict[str, Any] | None:
    """Convert an OpenCode v2 or v1 message object to UI format.

    OpenCode v2 schema:
      {"id": "msg_...", "type": "user"|"assistant", "time": {"created": ms},
       "content": [{"type": "reasoning"|"text"|"tool", "text": "...", "name": "..."}]}
    """
    info = raw.get("info") if isinstance(raw.get("info"), dict) else raw
    parts = (
        raw.get("content")
        if isinstance(raw.get("content"), list)
        else (raw.get("parts") if isinstance(raw.get("parts"), list) else [])
    )

    if info.get("synthetic") is True or raw.get("synthetic") is True:
        return None

    role = str(
        info.get("type")
        or info.get("role")
        or raw.get("type")
        or raw.get("role")
        or raw.get("author")
        or ""
    ).lower()
    if role == "system":
        return None

    msg_id = str(info.get("id") or raw.get("id") or "")
    error_obj = info.get("error") or raw.get("error")

    text, tools = _extract_message_text(parts)
    if not text and isinstance(raw.get("text"), str):
        text = raw["text"].strip()
    if not text and isinstance(raw.get("content"), str):
        text = raw["content"].strip()

    # Filter out internal OpenCode synthetic system notices
    if text.startswith("The server restarted while you were working.") or text.startswith(
        "Today's date is now:"
    ):
        return None

    if error_obj:
        rec_type = "ERROR_MESSAGE"
        if isinstance(error_obj, dict):
            text = str(error_obj.get("message") or error_obj.get("data") or error_obj)
        else:
            text = str(error_obj)
    elif role == "user":
        rec_type = "USER_INPUT"
    else:
        rec_type = "PLANNER_RESPONSE"

    if not text and tools:
        text = f"[Running tools: {', '.join(tools)}]"
    if not text:
        return None

    created_raw = (info.get("time") or {}).get("created") if isinstance(info.get("time"), dict) else None
    created_ts = 0.0
    created_at = ""
    if isinstance(created_raw, (int, float)) and created_raw > 0:
        created_ts = created_raw / 1000.0 if created_raw > 1e12 else float(created_raw)
        created_at = datetime.fromtimestamp(created_ts).isoformat(timespec="seconds")
    elif isinstance(info.get("created_at"), str):
        created_at = info["created_at"]

    return {
        "conversation_id": session_id,
        "step_index": msg_id or None,
        "type": rec_type,
        "status": "DONE",
        "created_at": created_at,
        "_ts": created_ts,
        "text": text,
        "tools": tools,
    }


class OpenCodeProvider(BaseProvider):
    id = "opencode"
    display_name = "OpenCode (127.0.0.1)"
    badge_prefix = "OC"

    def __init__(self, on_event: EventCallback, base_url: str | None = None) -> None:
        super().__init__(on_event)
        config.assert_localhost_only()
        self.base_url = (
            base_url.rstrip("/")
            if base_url
            else f"http://{config.OPENCODE_HOST}:{config.OPENCODE_PORT}"
        )
        self.api_prefix: str = "/api"
        self.server_version: str = ""
        self.reachable: bool = False
        self.last_error: str | None = "Not checked yet"
        self.agent_status: str = "IDLE"
        self.active_session_id: str | None = None
        self.selected_model: str = ""
        self.selected_project: str = ""
        self.available_models: list[dict[str, str]] = []
        self.available_projects: list[dict[str, str]] = []
        self.recent_messages: list[dict[str, Any]] = []
        self._stream_buffers: dict[str, str] = {}
        self._stream_tools: dict[str, list[str]] = {}
        self._pending_permissions: dict[str, dict[str, Any]] = {}
        self._pending_questions: dict[str, dict[str, Any]] = {}
        self._health_task: asyncio.Task[None] | None = None
        self._sse_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._ready_event = asyncio.Event()

    @property
    def api_base(self) -> str:
        return f"{self.base_url}{self.api_prefix}"

    def _json_headers(self) -> dict[str, str]:
        return {"Accept": "application/json"}

    def _auth(self) -> aiohttp.BasicAuth | None:
        if config.OPENCODE_PASSWORD:
            return aiohttp.BasicAuth(
                config.OPENCODE_USERNAME or "opencode", config.OPENCODE_PASSWORD
            )
        return None

    def public_health(self) -> dict[str, Any]:
        return {
            "prefix": self.badge_prefix,
            "reachable": self.reachable,
            "ready": self.reachable,
            "target_title": f"OpenCode ({self.active_session_id[:8]})"
            if self.active_session_id
            else "OpenCode",
            "input_selector": self.base_url,
            "error": self.last_error,
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "status": self.agent_status,
            "conversation_id": self.active_session_id,
            "messages": list(self.recent_messages),
        }

    def _upsert_message(self, msg: dict[str, Any]) -> None:
        key = msg.get("step_index")
        if key:
            for idx in range(len(self.recent_messages) - 1, -1, -1):
                if (
                    self.recent_messages[idx].get("step_index") == key
                    and self.recent_messages[idx].get("type") == msg.get("type")
                ):
                    self.recent_messages[idx] = msg
                    return
        self.recent_messages.append(msg)
        if len(self.recent_messages) > config.RECENT_HISTORY_LIMIT:
            self.recent_messages = self.recent_messages[-config.RECENT_HISTORY_LIMIT :]

    def _build_action_buttons(self) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        for perm_id, perm in self._pending_permissions.items():
            title = str(
                perm.get("title")
                or perm.get("permission")
                or perm.get("tool")
                or perm.get("action")
                or "Permission required"
            )
            patterns = perm.get("patterns") or perm.get("pattern") or perm.get("metadata") or ""
            if isinstance(patterns, list):
                patterns = ", ".join(str(x) for x in patterns)
            elif isinstance(patterns, dict):
                patterns = str(patterns.get("command") or patterns.get("path") or "")
            ctx = f"{title}: {patterns}".strip(": ")[:280]
            for label, kind, reply_val in (
                ("Allow once", "approve", "once"),
                ("Allow always", "approve", "always"),
                ("Reject", "reject", "reject"),
            ):
                actions.append(
                    {
                        "index": len(actions),
                        "label": label,
                        "kind": kind,
                        "context": ctx,
                        "action_id": f"perm:{perm_id}:{reply_val}",
                    }
                )
        for q_id, q_obj in self._pending_questions.items():
            questions = q_obj.get("questions") if isinstance(q_obj.get("questions"), list) else []
            first_q = questions[0] if questions and isinstance(questions[0], dict) else q_obj
            q_text = str(
                first_q.get("question")
                or first_q.get("header")
                or first_q.get("title")
                or "Question from OpenCode"
            )[:260]
            options = first_q.get("options") if isinstance(first_q.get("options"), list) else []
            for opt in options[:6]:
                if isinstance(opt, dict):
                    opt_label = str(opt.get("label") or opt.get("value") or "").strip()
                else:
                    opt_label = str(opt).strip()
                if not opt_label:
                    continue
                lower = opt_label.lower()
                kind = "reject" if any(k in lower for k in ("reddet", "reject", "deny", "cancel", "no")) else "approve"
                actions.append(
                    {
                        "index": len(actions),
                        "label": opt_label,
                        "kind": kind,
                        "context": q_text,
                        "action_id": f"q:{q_id}:{opt_label}",
                    }
                )
        return actions

    def get_cached_actions(self) -> list[dict[str, Any]]:
        return self._build_action_buttons()

    async def refresh_actions(self) -> list[dict[str, Any]]:
        return self._build_action_buttons()

    async def refresh_health(self) -> dict[str, Any]:
        prev = self.public_health()
        timeout = aiohttp.ClientTimeout(total=3.0)
        try:
            async with aiohttp.ClientSession(
                timeout=timeout, auth=self._auth(), headers=self._json_headers()
            ) as session:
                # 1. Detect OpenCode v2 (/api/info) vs legacy v1 (/session)
                detected = False
                async with session.get(f"{self.base_url}/api/info") as info_resp:
                    if info_resp.status == 401:
                        self.reachable = False
                        self.last_error = "OpenCode returned HTTP 401 — set OPENCODE_SERVER_PASSWORD before starting."
                        detected = True
                    elif (
                        info_resp.status == 200
                        and "application/json" in (info_resp.headers.get("Content-Type") or "").lower()
                    ):
                        info = await info_resp.json()
                        self.api_prefix = "/api"
                        self.server_version = str(info.get("version") or "")
                        self.reachable = True
                        self._ready_event.set()
                        self.last_error = None
                        detected = True

                if not detected:
                    # Fallback for OpenCode v1 (root /session JSON)
                    async with session.get(f"{self.base_url}/session") as v1_resp:
                        if v1_resp.status == 401:
                            self.reachable = False
                            self.last_error = "OpenCode returned HTTP 401 — set OPENCODE_SERVER_PASSWORD before starting."
                        elif (
                            v1_resp.status == 200
                            and "application/json" in (v1_resp.headers.get("Content-Type") or "").lower()
                        ):
                            self.api_prefix = ""
                            self.reachable = True
                            self._ready_event.set()
                            self.last_error = None
                        else:
                            self.reachable = False
                            self.last_error = f"OpenCode did not return JSON at /api/info or /session (HTTP {v1_resp.status})"

                # 2. Sync active session & recent messages (2-way sync with OpenCode Web UI)
                if self.reachable:
                    async with session.get(f"{self.api_base}/session") as s_resp:
                        if (
                            s_resp.status == 200
                            and "application/json" in (s_resp.headers.get("Content-Type") or "").lower()
                        ):
                            data = _unwrap_data(await s_resp.json())
                            if isinstance(data, list) and data:
                                all_sessions = [s for s in data if isinstance(s, dict) and s.get("id")]
                                self._collect_projects_from_sessions(all_sessions)
                                filtered = all_sessions
                                if self.selected_project:
                                    proj_matches = [
                                        s for s in all_sessions
                                        if isinstance(s.get("location"), dict)
                                        and str(s["location"].get("directory") or "").strip() == self.selected_project
                                    ]
                                    if proj_matches:
                                        filtered = proj_matches
                                filtered.sort(
                                    key=lambda s: (s.get("time") or {}).get("updated", 0)
                                    if isinstance(s.get("time"), dict)
                                    else 0,
                                    reverse=True,
                                )
                                if filtered:
                                    latest_sid = str(filtered[0]["id"])
                                    switched = self.active_session_id is not None and latest_sid != self.active_session_id
                                    if not self.active_session_id or switched:
                                        self.active_session_id = latest_sid
                                        loc = (filtered[0].get("location") or {}).get("directory") if isinstance(filtered[0].get("location"), dict) else None
                                        if loc and not self.selected_project:
                                            self.selected_project = str(loc)
                                    await self._load_session_history(
                                        session, self.active_session_id, emit_diff=not switched
                                    )
                                    if switched:
                                        await self.emit(
                                            {
                                                "event": "conversation_switched",
                                                "conversation_id": self.active_session_id,
                                                "status": self.agent_status,
                                                "messages": list(self.recent_messages),
                                            }
                                        )
                if self.reachable and not self.available_models:
                    await self._refresh_models(session)
        except Exception as exc:
            self.reachable = False
            self.last_error = (
                f"OpenCode server not reachable at {self.base_url} ({type(exc).__name__}: {exc}). "
                f"Start it with: opencode serve --hostname 127.0.0.1 --port {config.OPENCODE_PORT}"
            )

        curr = self.public_health()
        if curr != prev:
            await self.emit({"event": "cdp_status", "cdp": curr})
        return curr

    async def _refresh_models(self, session: aiohttp.ClientSession) -> list[dict[str, str]]:
        """Discover available OpenCode models from /api/model or /api/provider."""
        found: list[dict[str, str]] = []
        seen: set[str] = set()
        for url in (f"{self.api_base}/model", f"{self.api_base}/provider"):
            try:
                async with session.get(url) as resp:
                    if resp.status != 200 or "application/json" not in (resp.headers.get("Content-Type") or "").lower():
                        continue
                    data = _unwrap_data(await resp.json())
                    if isinstance(data, list):
                        for item in data:
                            if not isinstance(item, dict):
                                continue
                            # Direct model entry
                            pid = str(item.get("providerID") or item.get("provider") or "")
                            mid = str(item.get("modelID") or item.get("id") or "")
                            name = str(item.get("name") or mid)
                            if pid and mid and url.endswith("/model"):
                                key = f"{pid}/{mid}"
                                if key not in seen:
                                    seen.add(key)
                                    found.append({"id": key, "label": f"{name} ({pid})"})
                            # Nested models inside provider entry
                            models_field = item.get("models")
                            prov_id = str(item.get("id") or pid)
                            if isinstance(models_field, dict):
                                for m_key, m_val in models_field.items():
                                    m_name = str((m_val or {}).get("name") or m_key) if isinstance(m_val, dict) else str(m_key)
                                    full_id = f"{prov_id}/{m_key}"
                                    if full_id not in seen:
                                        seen.add(full_id)
                                        found.append({"id": full_id, "label": f"{m_name} ({prov_id})"})
                            elif isinstance(models_field, list):
                                for m_val in models_field:
                                    if isinstance(m_val, dict) and m_val.get("id"):
                                        m_id = str(m_val["id"])
                                        m_name = str(m_val.get("name") or m_id)
                                        full_id = f"{prov_id}/{m_id}"
                                        if full_id not in seen:
                                            seen.add(full_id)
                                            found.append({"id": full_id, "label": f"{m_name} ({prov_id})"})
            except Exception:
                continue
            if found:
                break
        self.available_models = found[:80]
        return self.available_models

    async def list_models(self) -> list[dict[str, str]]:
        if self.reachable and not self.available_models:
            timeout = aiohttp.ClientTimeout(total=3.0)
            try:
                async with aiohttp.ClientSession(
                    timeout=timeout, auth=self._auth(), headers=self._json_headers()
                ) as session:
                    await self._refresh_models(session)
            except Exception:
                pass
        return list(self.available_models)

    def get_selected_model(self) -> str:
        return self.selected_model

    async def set_model(self, model_id: str, effort: str = "") -> str:
        self.selected_model = model_id.strip()
        return self.selected_model

    async def _load_session_history(
        self, session: aiohttp.ClientSession, session_id: str, *, emit_diff: bool = False
    ) -> None:
        try:
            async with session.get(f"{self.api_base}/session/{session_id}/message") as resp:
                if resp.status != 200 or "application/json" not in (resp.headers.get("Content-Type") or "").lower():
                    return
                data = _unwrap_data(await resp.json())
                if not isinstance(data, list):
                    return
                parsed: list[dict[str, Any]] = []
                for item in data:
                    if isinstance(item, dict):
                        norm = _normalize_opencode_message(item, session_id)
                        if norm:
                            parsed.append(norm)
                # Ensure chronological order
                parsed.sort(key=lambda m: m.get("_ts", 0.0))
                cleaned = [
                    {k: v for k, v in m.items() if k != "_ts"}
                    for m in parsed[-config.RECENT_HISTORY_LIMIT :]
                ]
                if not emit_diff:
                    self.recent_messages = cleaned
                    return

                if cleaned != self.recent_messages:
                    prev_ids = [m.get("step_index") for m in self.recent_messages]
                    new_ids = [m.get("step_index") for m in cleaned]
                    # If order changed or a temporary local optimistic echo was replaced, re-sync cleanly
                    order_changed = (
                        len(new_ids) < len(prev_ids)
                        or any(str(pid or "").startswith("local_") for pid in prev_ids)
                        or new_ids[: len(prev_ids)] != prev_ids
                    )
                    prev_map = {
                        (m.get("step_index"), m.get("type")): m.get("text")
                        for m in self.recent_messages
                    }
                    self.recent_messages = cleaned
                    if order_changed:
                        await self.emit(
                            {
                                "event": "conversation_switched",
                                "conversation_id": session_id,
                                "status": self.agent_status,
                                "messages": list(self.recent_messages),
                            }
                        )
                    else:
                        for m in cleaned:
                            k = (m.get("step_index"), m.get("type"))
                            if prev_map.get(k) != m.get("text"):
                                await self.emit({"event": "message", "data": m})
        except Exception as exc:
            logger.debug("Failed to load OpenCode history: %s", exc)

    def _collect_projects_from_sessions(self, sessions: list[dict[str, Any]]) -> None:
        seen = {p["path"] for p in self.available_projects}
        for s in sessions:
            loc = s.get("location")
            d = str(loc.get("directory") or "").strip() if isinstance(loc, dict) else ""
            if d and d not in seen:
                seen.add(d)
                label = d.rstrip("/\\").split("/")[-1].split("\\")[-1] or d
                self.available_projects.append({"path": d, "label": f"{label} ({d})"})

    async def list_projects(self) -> list[dict[str, str]]:
        if self.reachable:
            timeout = aiohttp.ClientTimeout(total=3.0)
            try:
                async with aiohttp.ClientSession(
                    timeout=timeout, auth=self._auth(), headers=self._json_headers()
                ) as session:
                    async with session.get(f"{self.api_base}/session") as resp:
                        if resp.status == 200 and "application/json" in (resp.headers.get("Content-Type") or "").lower():
                            data = _unwrap_data(await resp.json())
                            if isinstance(data, list):
                                self._collect_projects_from_sessions(
                                    [s for s in data if isinstance(s, dict)]
                                )
            except Exception:
                pass
        return list(self.available_projects)

    def get_selected_project(self) -> str:
        return self.selected_project

    async def set_project(self, directory: str) -> str:
        target = directory.strip()
        if not target:
            return self.selected_project
        self.selected_project = target
        if not any(p["path"] == target for p in self.available_projects):
            label = target.rstrip("/\\").split("/")[-1].split("\\")[-1] or target
            self.available_projects.insert(0, {"path": target, "label": f"{label} ({target})"})
        # Switch to latest session in this directory, or create a new one on next prompt
        self.active_session_id = None
        self.recent_messages = []
        if self.reachable:
            timeout = aiohttp.ClientTimeout(total=4.0)
            try:
                async with aiohttp.ClientSession(
                    timeout=timeout, auth=self._auth(), headers=self._json_headers()
                ) as session:
                    async with session.get(f"{self.api_base}/session") as resp:
                        if resp.status == 200 and "application/json" in (resp.headers.get("Content-Type") or "").lower():
                            data = _unwrap_data(await resp.json())
                            if isinstance(data, list):
                                matching = [
                                    s for s in data
                                    if isinstance(s, dict)
                                    and isinstance(s.get("location"), dict)
                                    and str(s["location"].get("directory") or "").strip() == target
                                    and s.get("id")
                                ]
                                if matching:
                                    matching.sort(
                                        key=lambda s: (s.get("time") or {}).get("updated", 0)
                                        if isinstance(s.get("time"), dict)
                                        else 0,
                                        reverse=True,
                                    )
                                    self.active_session_id = str(matching[0]["id"])
                                    await self._load_session_history(session, self.active_session_id)
            except Exception:
                pass
        await self.emit(
            {
                "event": "conversation_switched",
                "conversation_id": self.active_session_id,
                "status": self.agent_status,
                "messages": list(self.recent_messages),
            }
        )
        return self.selected_project

    async def _ensure_session(self, session: aiohttp.ClientSession) -> str:
        if self.active_session_id:
            return self.active_session_id
        # Check existing sessions first (matching selected_project if set)
        async with session.get(f"{self.api_base}/session") as resp:
            if resp.status == 200 and "application/json" in (resp.headers.get("Content-Type") or "").lower():
                data = _unwrap_data(await resp.json())
                if isinstance(data, list) and data:
                    candidates = [s for s in data if isinstance(s, dict) and s.get("id")]
                    if self.selected_project:
                        filtered = [
                            s for s in candidates
                            if isinstance(s.get("location"), dict)
                            and str(s["location"].get("directory") or "").strip() == self.selected_project
                        ]
                        candidates = filtered
                    if candidates:
                        self.active_session_id = str(candidates[0]["id"])
                        return self.active_session_id
        # Create a new session
        create_body: dict[str, Any] = {}
        if self.selected_project:
            create_body["directory"] = self.selected_project
            create_body["location"] = {"directory": self.selected_project}
        async with session.post(f"{self.api_base}/session", json=create_body) as resp:
            if resp.status not in (200, 201):
                raise RuntimeError(f"Failed to create OpenCode session (HTTP {resp.status})")
            created = _unwrap_data(await resp.json())
            sid = ""
            if isinstance(created, dict):
                sid = str(
                    created.get("id")
                    or created.get("sessionID")
                    or (created.get("session") or {}).get("id")
                    or ""
                )
            if not sid:
                raise RuntimeError(f"OpenCode did not return a session ID (payload={str(created)[:120]})")
            self.active_session_id = sid
            await self.emit(
                {
                    "event": "conversation_switched",
                    "conversation_id": sid,
                    "status": self.agent_status,
                    "messages": list(self.recent_messages),
                }
            )
            return sid

    async def send_prompt(self, prompt_text: str) -> dict[str, Any]:
        text = prompt_text.strip()
        if not text:
            raise ValueError("Prompt text cannot be empty")
        if len(text) > config.MAX_PROMPT_LENGTH:
            raise ValueError(f"Prompt exceeds maximum length ({config.MAX_PROMPT_LENGTH} chars)")

        timeout = aiohttp.ClientTimeout(total=15.0)
        async with aiohttp.ClientSession(
            timeout=timeout, auth=self._auth(), headers=self._json_headers()
        ) as session:
            try:
                sid = await self._ensure_session(session)
            except aiohttp.ClientError as exc:
                raise ConnectionError(f"OpenCode server not reachable: {exc}") from exc

            model_obj: dict[str, str] | None = None
            if self.selected_model and "/" in self.selected_model:
                prov_id, mod_id = self.selected_model.split("/", 1)
                model_obj = {"providerID": prov_id, "modelID": mod_id}

            # OpenCode v2 /api/session/{id}/prompt expects {"text": "..."}
            v2_payload: dict[str, Any] = {"text": text}
            if model_obj:
                v2_payload["model"] = model_obj

            # Legacy v1 /prompt_async and /message expect {"parts": [{"type": "text", "text": "..."}]}
            v1_payload: dict[str, Any] = {"parts": [{"type": "text", "text": text}]}
            if model_obj:
                v1_payload["model"] = model_obj

            endpoints = [
                (f"{self.api_base}/session/{sid}/prompt", v2_payload, "opencode_v2_prompt"),
                (f"{self.api_base}/session/{sid}/prompt_async", v1_payload, "opencode_prompt_async"),
                (f"{self.api_base}/session/{sid}/message", v1_payload, "opencode_message"),
            ]
            last_err = "Failed to send prompt to OpenCode"
            for url, payload, via in endpoints:
                async with session.post(url, json=payload) as resp:
                    if resp.status in (200, 201, 202, 204):
                        self.agent_status = "RUNNING"
                        user_msg = {
                            "conversation_id": sid,
                            "step_index": f"local_{int(datetime.now().timestamp() * 1000)}",
                            "type": "USER_INPUT",
                            "status": "DONE",
                            "created_at": datetime.now().isoformat(timespec="seconds"),
                            "text": text,
                            "tools": [],
                        }
                        self._upsert_message(user_msg)
                        await self.emit({"event": "message", "data": user_msg})
                        await self.emit({"event": "status", "status": "RUNNING"})
                        return {"ok": True, "session_id": sid, "submitted_via": via}
                    if resp.status == 404:
                        continue
                    err_txt = await resp.text()
                    last_err = f"OpenCode {url} failed ({resp.status}): {err_txt[:200]}"
                    break
            raise RuntimeError(last_err)

    async def click_action(
        self, label: str, index: int = 0, action_id: str | None = None
    ) -> dict[str, Any]:
        if not action_id or ":" not in action_id:
            cached = self._build_action_buttons()
            chosen = next(
                (a for a in cached if a["label"].lower() == label.lower()), None
            )
            if not chosen:
                raise RuntimeError("Action prompt is no longer active")
            action_id = str(chosen["action_id"])

        parts = action_id.split(":", 2)
        if len(parts) == 3 and parts[0] == "q":
            _, q_id, answer_label = parts
            q_obj = self._pending_questions.get(q_id) or {}
            sid = str(q_obj.get("sessionID") or self.active_session_id or "")
            timeout = aiohttp.ClientTimeout(total=10.0)
            async with aiohttp.ClientSession(
                timeout=timeout, auth=self._auth(), headers=self._json_headers()
            ) as session:
                q_endpoints: list[tuple[str, dict[str, Any]]] = []
                if sid:
                    q_endpoints.append(
                        (f"{self.api_base}/session/{sid}/question/{q_id}/reply", {"answers": [[answer_label]]})
                    )
                q_endpoints.append(
                    (f"{self.api_base}/question/{q_id}/reply", {"answers": [[answer_label]]})
                )
                last_err = "Failed to answer OpenCode question"
                for url, body in q_endpoints:
                    try:
                        async with session.post(url, json=body) as resp:
                            if resp.status in (200, 201, 204):
                                self._pending_questions.pop(q_id, None)
                                await self.emit(
                                    {"event": "actions", "actions": self._build_action_buttons()}
                                )
                                return {"ok": True, "clicked": answer_label}
                            last_err = f"HTTP {resp.status}: {(await resp.text())[:150]}"
                    except Exception as exc:
                        last_err = str(exc)
                raise RuntimeError(last_err)

        if len(parts) == 3 and parts[0] == "perm":
            _, perm_id, reply_val = parts
        else:
            perm_id, reply_val = action_id.split(":", 1)
        perm_obj = self._pending_permissions.get(perm_id) or {}
        sid = str(perm_obj.get("sessionID") or self.active_session_id or "")
        timeout = aiohttp.ClientTimeout(total=10.0)
        async with aiohttp.ClientSession(
            timeout=timeout, auth=self._auth(), headers=self._json_headers()
        ) as session:
            endpoints: list[tuple[str, dict[str, Any]]] = []
            if sid:
                # OpenCode v2 primary endpoint
                endpoints.append(
                    (f"{self.api_base}/session/{sid}/permission/{perm_id}/reply", {"decision": reply_val})
                )
                endpoints.append(
                    (f"{self.api_base}/session/{sid}/permissions/{perm_id}", {"response": reply_val})
                )
            endpoints.append(
                (f"{self.api_base}/permission/{perm_id}/reply", {"decision": reply_val, "reply": reply_val})
            )
            last_err = "Failed to send permission reply"
            for url, body in endpoints:
                try:
                    async with session.post(url, json=body) as resp:
                        if resp.status in (200, 201, 204):
                            self._pending_permissions.pop(perm_id, None)
                            await self.emit(
                                {"event": "actions", "actions": self._build_action_buttons()}
                            )
                            return {"ok": True, "clicked": label, "reply": reply_val}
                        last_err = f"HTTP {resp.status}: {(await resp.text())[:150]}"
                except Exception as exc:
                    last_err = str(exc)
            raise RuntimeError(last_err)

    async def _handle_sse_event(self, raw_data: str) -> None:
        try:
            evt = json.loads(raw_data)
        except json.JSONDecodeError:
            return
        if not isinstance(evt, dict):
            return

        etype = str(evt.get("type") or "")
        props = (
            evt.get("properties")
            if isinstance(evt.get("properties"), dict)
            else (
                evt.get("data")
                if isinstance(evt.get("data"), dict)
                else (evt.get("payload") if isinstance(evt.get("payload"), dict) else evt)
            )
        )

        # --- OpenCode v2 execution lifecycle ---
        if etype == "session.execution.started":
            if self.agent_status != "RUNNING":
                self.agent_status = "RUNNING"
                await self.emit({"event": "status", "status": "RUNNING"})
        elif etype in {"session.execution.succeeded", "session.execution.interrupted", "session.idle"}:
            if self.agent_status != "IDLE":
                self.agent_status = "IDLE"
                await self.emit({"event": "status", "status": "IDLE"})
        elif etype in {"session.execution.failed", "session.error"}:
            self.agent_status = "ERROR"
            err_msg = str(props.get("error") or props.get("message") or "OpenCode session error")
            msg = {
                "conversation_id": self.active_session_id or "",
                "step_index": f"err_{int(datetime.now().timestamp() * 1000)}",
                "type": "ERROR_MESSAGE",
                "status": "ERROR",
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "text": err_msg,
                "tools": [],
            }
            self._upsert_message(msg)
            await self.emit({"event": "message", "data": msg})
            await self.emit({"event": "status", "status": "ERROR"})
        elif etype == "session.status":
            st = props.get("status")
            st_type = str(st.get("type") if isinstance(st, dict) else st or "").lower()
            new_status = "RUNNING" if st_type in {"busy", "running", "retry"} else "IDLE"
            if new_status != self.agent_status:
                self.agent_status = new_status
                await self.emit({"event": "status", "status": new_status})

        # --- OpenCode v2 streaming text & tools ---
        elif etype in {"session.text.started", "session.text.delta", "session.text.ended"}:
            sid = str(props.get("sessionID") or self.active_session_id or "")
            if sid and not self.active_session_id:
                self.active_session_id = sid
            block_id = str(
                props.get("messageID")
                or props.get("stepID")
                or props.get("id")
                or f"stream_{sid}"
            )
            if etype == "session.text.started":
                self._stream_buffers.setdefault(block_id, "")
            elif etype == "session.text.delta":
                delta = str(props.get("text") or props.get("delta") or "")
                if delta:
                    self._stream_buffers[block_id] = self._stream_buffers.get(block_id, "") + delta
                    norm = {
                        "conversation_id": sid,
                        "step_index": block_id,
                        "type": "PLANNER_RESPONSE",
                        "status": "RUNNING",
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                        "text": self._stream_buffers[block_id],
                        "tools": list(self._stream_tools.get(block_id, [])),
                    }
                    self._upsert_message(norm)
                    await self.emit({"event": "message", "data": norm})
            elif etype == "session.text.ended":
                final_text = str(props.get("text") or self._stream_buffers.get(block_id) or "").strip()
                if final_text:
                    norm = {
                        "conversation_id": sid,
                        "step_index": block_id,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                        "text": final_text,
                        "tools": list(self._stream_tools.get(block_id, [])),
                    }
                    self._upsert_message(norm)
                    await self.emit({"event": "message", "data": norm})
        elif etype == "session.tool.called":
            sid = str(props.get("sessionID") or self.active_session_id or "")
            block_id = str(props.get("messageID") or props.get("stepID") or f"stream_{sid}")
            tname = str(props.get("tool") or props.get("name") or "tool")
            tlist = self._stream_tools.setdefault(block_id, [])
            if tname not in tlist:
                tlist.append(tname)
            cur_text = self._stream_buffers.get(block_id) or f"[Running tools: {', '.join(tlist)}]"
            norm = {
                "conversation_id": sid,
                "step_index": block_id,
                "type": "PLANNER_RESPONSE",
                "status": "RUNNING",
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "text": cur_text,
                "tools": list(tlist),
            }
            self._upsert_message(norm)
            await self.emit({"event": "message", "data": norm})

        # --- Message object updates (v1 & v2) ---
        elif etype in {"message.updated", "message.part.updated"}:
            sid = str(
                props.get("sessionID")
                or (props.get("info") or {}).get("sessionID")
                or (props.get("part") or {}).get("sessionID")
                or self.active_session_id
                or ""
            )
            if sid and not self.active_session_id:
                self.active_session_id = sid
            if etype == "message.part.updated" and isinstance(props.get("part"), dict):
                part = props["part"]
                msg_id = str(part.get("messageID") or part.get("id") or "")
                text, tools = _extract_message_text([part])
                if text or tools:
                    norm = {
                        "conversation_id": sid,
                        "step_index": msg_id or None,
                        "type": "PLANNER_RESPONSE",
                        "status": "RUNNING",
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                        "text": text or f"[Running tools: {', '.join(tools)}]",
                        "tools": tools,
                    }
                    self._upsert_message(norm)
                    await self.emit({"event": "message", "data": norm})
            else:
                norm = _normalize_opencode_message(props, sid)
                if norm:
                    self._upsert_message(norm)
                    await self.emit({"event": "message", "data": norm})

        # --- Permission requests (v1 & v2) ---
        elif etype in {"permission.updated", "permission.asked", "session.permission.asked"}:
            inner = props.get("request") if isinstance(props.get("request"), dict) else props
            perm_id = str(
                inner.get("requestID")
                or inner.get("permissionID")
                or inner.get("id")
                or props.get("requestID")
                or props.get("id")
                or ""
            )
            if perm_id:
                merged = dict(props)
                if isinstance(inner, dict):
                    merged.update(inner)
                logger.info("OpenCode permission asked: id=%s keys=%s", perm_id, sorted(merged.keys()))
                self._pending_permissions[perm_id] = merged
                await self.emit({"event": "actions", "actions": self._build_action_buttons()})
        elif etype in {"permission.replied", "session.permission.replied"}:
            inner = props.get("request") if isinstance(props.get("request"), dict) else props
            perm_id = str(
                inner.get("requestID")
                or inner.get("permissionID")
                or inner.get("id")
                or props.get("requestID")
                or props.get("permissionID")
                or props.get("id")
                or ""
            )
            if perm_id and perm_id in self._pending_permissions:
                self._pending_permissions.pop(perm_id, None)
                await self.emit({"event": "actions", "actions": self._build_action_buttons()})

        # --- Interactive Question requests (question.asked) ---
        elif etype in {"question.asked", "session.question.asked"}:
            inner = props.get("request") if isinstance(props.get("request"), dict) else props
            q_id = str(
                inner.get("requestID")
                or inner.get("id")
                or props.get("requestID")
                or props.get("id")
                or ""
            )
            if q_id:
                merged = dict(props)
                if isinstance(inner, dict):
                    merged.update(inner)
                self._pending_questions[q_id] = merged
                await self.emit({"event": "actions", "actions": self._build_action_buttons()})
        elif etype in {"question.replied", "session.question.replied", "question.rejected"}:
            inner = props.get("request") if isinstance(props.get("request"), dict) else props
            q_id = str(
                inner.get("requestID")
                or inner.get("id")
                or props.get("requestID")
                or props.get("id")
                or ""
            )
            if q_id and q_id in self._pending_questions:
                self._pending_questions.pop(q_id, None)
                await self.emit({"event": "actions", "actions": self._build_action_buttons()})

    async def _health_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.refresh_health()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                pass

    async def _sse_loop(self) -> None:
        while not self._stop_event.is_set():
            if not self.reachable:
                self._ready_event.clear()
                wait_ready = asyncio.create_task(self._ready_event.wait())
                wait_stop = asyncio.create_task(self._stop_event.wait())
                done, pending = await asyncio.wait(
                    {wait_ready, wait_stop}, return_when=asyncio.FIRST_COMPLETED
                )
                for p in pending:
                    p.cancel()
                if self._stop_event.is_set():
                    break
                continue
            try:
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=5.0, sock_read=None)
                async with aiohttp.ClientSession(timeout=timeout, auth=self._auth()) as session:
                    sse_urls = [f"{self.api_base}/event", f"{self.base_url}/global/event", f"{self.base_url}/event"]
                    connected = False
                    for sse_url in sse_urls:
                        async with session.get(
                            sse_url,
                            headers={"Accept": "text/event-stream"},
                        ) as resp:
                            ctype = (resp.headers.get("Content-Type") or "").lower()
                            if resp.status != 200 or "text/event-stream" not in ctype:
                                continue
                            connected = True
                            data_buf: list[str] = []
                            async for raw_line in resp.content:
                                if self._stop_event.is_set():
                                    break
                                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                                if line.startswith("data:"):
                                    data_buf.append(line[5:].lstrip())
                                elif line == "" and data_buf:
                                    await self._handle_sse_event("\n".join(data_buf))
                                    data_buf.clear()
                            break
                    if not connected:
                        await asyncio.sleep(3.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("OpenCode SSE reconnect: %s", exc)
                await asyncio.sleep(3.0)

    async def start(self) -> None:
        self._stop_event.clear()
        self._health_task = asyncio.create_task(self._health_loop(), name="opencode-health")
        self._sse_task = asyncio.create_task(self._sse_loop(), name="opencode-sse")

    async def stop(self) -> None:
        self._stop_event.set()
        for task in (self._health_task, self._sse_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._health_task = None
        self._sse_task = None
