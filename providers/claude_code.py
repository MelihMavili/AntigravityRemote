"""Claude Code CLI provider adapter (`claude -p --output-format stream-json`).

Runs Anthropic's local `claude` CLI in streaming JSON mode via safe
subprocess_exec (no shell) and automatically resumes the session across turns.
Works identically on Windows, macOS, and Linux with zero extra pip packages.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
from datetime import datetime
from typing import Any

import config
from providers.base import BaseProvider, EventCallback

logger = logging.getLogger("antigravity_remote.provider.claude_code")


def _find_claude_bin() -> str | None:
    override = os.environ.get("CLAUDE_BIN", "").strip()
    if override and shutil.which(override):
        return override
    if override and os.path.isfile(override):
        return override
    return shutil.which("claude")


class ClaudeCodeProvider(BaseProvider):
    id = "claude_code"
    display_name = "Claude Code (CLI)"
    badge_prefix = "CLAUDE"

    def __init__(
        self,
        on_event: EventCallback,
        bin_override: list[str] | None = None,
        workdir: str | None = None,
    ) -> None:
        super().__init__(on_event)
        self._bin_override = bin_override
        self.workdir = workdir or os.environ.get("AGENT_WORKDIR") or str(config.PROJECT_DIR)
        self.bin_path: str | None = None
        self.agent_status: str = "IDLE"
        self.session_id: str | None = None
        self.selected_model: str = ""
        self.recent_messages: list[dict[str, Any]] = []
        self._proc: asyncio.subprocess.Process | None = None
        self._run_task: asyncio.Task[None] | None = None
        self._turn_seq: int = 0

    def _resolve_cmd_prefix(self) -> list[str] | None:
        if self._bin_override:
            return list(self._bin_override)
        self.bin_path = _find_claude_bin()
        if not self.bin_path:
            return None
        if sys.platform == "win32" and self.bin_path.lower().endswith((".cmd", ".bat")):
            return ["cmd.exe", "/c", self.bin_path]
        return [self.bin_path]

    def public_health(self) -> dict[str, Any]:
        prefix = self._resolve_cmd_prefix()
        ready = prefix is not None
        return {
            "prefix": self.badge_prefix,
            "reachable": ready,
            "ready": ready,
            "target_title": "Claude Code CLI",
            "input_selector": prefix[0] if prefix else None,
            "error": None
            if ready
            else "Claude Code CLI ('claude') not found in PATH. Install it or set CLAUDE_BIN.",
        }

    async def refresh_health(self) -> dict[str, Any]:
        return self.public_health()

    def snapshot(self) -> dict[str, Any]:
        return {
            "status": self.agent_status,
            "conversation_id": self.session_id,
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

    def get_cached_actions(self) -> list[dict[str, Any]]:
        if self._proc is not None and self._proc.returncode is None:
            return [
                {
                    "index": 0,
                    "label": "Stop Claude",
                    "kind": "reject",
                    "context": "Claude Code CLI is currently running a task.",
                    "action_id": "stop",
                }
            ]
        return []

    async def refresh_actions(self) -> list[dict[str, Any]]:
        return self.get_cached_actions()

    async def click_action(
        self, label: str, index: int = 0, action_id: str | None = None
    ) -> dict[str, Any]:
        if self._proc is not None and self._proc.returncode is None:
            try:
                self._proc.terminate()
            except ProcessLookupError:
                pass
            self.agent_status = "IDLE"
            await self.emit({"event": "status", "status": "IDLE"})
            await self.emit({"event": "actions", "actions": []})
            return {"ok": True, "clicked": label}
        raise RuntimeError("No running Claude Code process to stop")

    async def list_models(self) -> list[dict[str, str]]:
        return [
            {"id": "sonnet", "label": "Claude Sonnet"},
            {"id": "opus", "label": "Claude Opus"},
            {"id": "haiku", "label": "Claude Haiku"},
        ]

    def get_selected_model(self) -> str:
        return self.selected_model

    async def set_model(self, model_id: str, effort: str = "") -> str:
        self.selected_model = model_id.strip()
        return self.selected_model

    async def list_projects(self) -> list[dict[str, str]]:
        return [{"path": self.workdir, "label": self.workdir}]

    def get_selected_project(self) -> str:
        return self.workdir

    async def set_project(self, directory: str) -> str:
        target = os.path.expanduser(directory.strip())
        if not target or not os.path.isdir(target):
            raise ValueError(f"Directory does not exist: {target!r}")
        self.workdir = target
        self.session_id = None
        return self.workdir

    async def send_prompt(self, prompt_text: str) -> dict[str, Any]:
        text = prompt_text.strip()
        if not text:
            raise ValueError("Prompt text cannot be empty")
        if len(text) > config.MAX_PROMPT_LENGTH:
            raise ValueError(f"Prompt exceeds maximum length ({config.MAX_PROMPT_LENGTH} chars)")

        prefix = self._resolve_cmd_prefix()
        if not prefix:
            raise ConnectionError("Claude Code CLI ('claude') not found in PATH")
        if self._proc is not None and self._proc.returncode is None:
            raise RuntimeError("Claude Code is already running a task. Stop it first or wait.")

        self._turn_seq += 1
        user_msg = {
            "conversation_id": self.session_id or "claude",
            "step_index": f"u_{self._turn_seq}",
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "text": text,
            "tools": [],
        }
        self._upsert_message(user_msg)
        self.agent_status = "RUNNING"
        await self.emit({"event": "message", "data": user_msg})
        await self.emit({"event": "status", "status": "RUNNING"})

        args = [*prefix, "-p", "--verbose", "--output-format", "stream-json"]
        if self.selected_model:
            args.extend(["--model", self.selected_model])
        if self.session_id:
            args.extend(["--resume", self.session_id])
        args.append(text)

        self._run_task = asyncio.create_task(
            self._execute_cli(args, self._turn_seq), name="claude-cli-run"
        )
        return {"ok": True, "submitted_via": "claude_cli_stream_json"}

    async def _execute_cli(self, args: list[str], turn_id: int) -> None:
        assistant_step = f"a_{turn_id}"
        accumulated_text: list[str] = []
        seen_tools: list[str] = []
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *args,
                cwd=self.workdir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await self.emit({"event": "actions", "actions": self.get_cached_actions()})

            assert self._proc.stdout is not None
            async for raw_line in self._proc.stdout:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    accumulated_text.append(line)
                    await self._emit_assistant(assistant_step, "\n".join(accumulated_text), seen_tools, "RUNNING")
                    continue

                if not isinstance(ev, dict):
                    continue

                sid = ev.get("session_id")
                if isinstance(sid, str) and sid:
                    self.session_id = sid

                etype = str(ev.get("type") or "").lower()
                if etype == "assistant":
                    msg_obj = ev.get("message") if isinstance(ev.get("message"), dict) else {}
                    content = msg_obj.get("content")
                    if isinstance(content, list):
                        for block in content:
                            if not isinstance(block, dict):
                                continue
                            btype = block.get("type")
                            if btype == "text" and block.get("text"):
                                accumulated_text.append(str(block["text"]))
                            elif btype == "tool_use" and block.get("name"):
                                tname = str(block["name"])
                                if tname not in seen_tools:
                                    seen_tools.append(tname)
                    elif isinstance(content, str) and content.strip():
                        accumulated_text.append(content.strip())
                    if accumulated_text or seen_tools:
                        await self._emit_assistant(
                            assistant_step,
                            "\n".join(accumulated_text) or f"[Running tools: {', '.join(seen_tools)}]",
                            seen_tools,
                            "RUNNING",
                        )
                elif etype == "result":
                    res_text = str(ev.get("result") or "").strip()
                    is_err = bool(ev.get("is_error"))
                    if is_err:
                        await self._emit_error(res_text or "Claude Code returned an error")
                    elif res_text and not accumulated_text:
                        accumulated_text.append(res_text)
                        await self._emit_assistant(assistant_step, res_text, seen_tools, "DONE")

            rc = await self._proc.wait()
            stderr_txt = ""
            if self._proc.stderr is not None:
                stderr_txt = (await self._proc.stderr.read()).decode("utf-8", errors="replace").strip()

            if rc != 0 and self.agent_status != "IDLE":
                await self._emit_error(stderr_txt or f"Claude CLI exited with code {rc}")
                self.agent_status = "ERROR"
            else:
                if accumulated_text:
                    await self._emit_assistant(assistant_step, "\n".join(accumulated_text), seen_tools, "DONE")
                self.agent_status = "IDLE"
        except asyncio.CancelledError:
            if self._proc is not None and self._proc.returncode is None:
                self._proc.terminate()
            self.agent_status = "IDLE"
            raise
        except Exception as exc:
            logger.exception("Claude Code execution error")
            await self._emit_error(str(exc))
            self.agent_status = "ERROR"
        finally:
            self._proc = None
            await self.emit({"event": "status", "status": self.agent_status})
            await self.emit({"event": "actions", "actions": []})

    async def _emit_assistant(
        self, step_id: str, text: str, tools: list[str], status: str
    ) -> None:
        msg = {
            "conversation_id": self.session_id or "claude",
            "step_index": step_id,
            "type": "PLANNER_RESPONSE",
            "status": status,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "text": text,
            "tools": list(tools),
        }
        self._upsert_message(msg)
        await self.emit({"event": "message", "data": msg})

    async def _emit_error(self, error_text: str) -> None:
        msg = {
            "conversation_id": self.session_id or "claude",
            "step_index": f"err_{int(datetime.now().timestamp() * 1000)}",
            "type": "ERROR_MESSAGE",
            "status": "ERROR",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "text": error_text[:2000],
            "tools": [],
        }
        self._upsert_message(msg)
        await self.emit({"event": "message", "data": msg})

    async def start(self) -> None:
        self._resolve_cmd_prefix()

    async def stop(self) -> None:
        if self._run_task is not None:
            self._run_task.cancel()
            try:
                await self._run_task
            except asyncio.CancelledError:
                pass
            self._run_task = None
