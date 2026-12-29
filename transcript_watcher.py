"""Transcript watcher (Read Engine) for Antigravity IDE.

Monitors %USERPROFILE%\\.gemini\\antigravity\\brain and
%USERPROFILE%\\.gemini\\antigravity-ide\\brain for
.system_generated\\logs\\transcript_full.jsonl (fallback: transcript.jsonl).

On initial startup, existing records are loaded into recent context without
replaying them as new live notifications.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import config

logger = logging.getLogger("antigravity_remote.watcher")

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]

RELEVANT_TYPES = {"USER_INPUT", "PLANNER_RESPONSE", "ERROR_MESSAGE"}


_METADATA_BLOCK_RE = re.compile(
    r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", re.DOTALL | re.IGNORECASE
)
_SYSTEM_BLOCK_RE = re.compile(
    r"<SYSTEM_MESSAGE>.*?</SYSTEM_MESSAGE>", re.DOTALL | re.IGNORECASE
)
_USER_REQ_TAG_RE = re.compile(r"</?USER_REQUEST>", re.IGNORECASE)


def _clean_user_input(text: str) -> str:
    """Strip internal XML metadata wrappers from USER_INPUT transcript entries."""
    cleaned = _METADATA_BLOCK_RE.sub("", text)
    cleaned = _SYSTEM_BLOCK_RE.sub("", cleaned)
    cleaned = _USER_REQ_TAG_RE.sub("", cleaned)
    # Remove boilerplate notice prefix if present after stripping blocks
    cleaned = cleaned.replace(
        "The following is a  not actually sent by the user. It is provided by the system as important information to pay attention to.",
        "",
    )
    return cleaned.strip()


def _stringify_content(value: Any) -> str:
    """Safely convert transcript content/error fields into displayable text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content") or ""
                if text:
                    parts.append(str(text))
        return "\n".join(parts).strip()
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value).strip()


def _summarize_tool_calls(tool_calls: Any) -> list[str]:
    """Extract concise tool names from a PLANNER_RESPONSE tool_calls field."""
    if not isinstance(tool_calls, list):
        return []
    names: list[str] = []
    for tc in tool_calls:
        if isinstance(tc, dict):
            name = (
                tc.get("name")
                or tc.get("tool_name")
                or (tc.get("function") or {}).get("name")
            )
            if name:
                names.append(str(name))
        elif isinstance(tc, str):
            names.append(tc)
    return names


def discover_transcript_files() -> list[tuple[float, str, Path]]:
    """Return all candidate transcript files sorted by mtime descending.

    Each tuple is (mtime, conversation_id, path).
    Prefers transcript_full.jsonl over transcript.jsonl per conversation.
    """
    found: list[tuple[float, str, Path]] = []
    for root in config.BRAIN_DIRS:
        if not root.exists():
            continue
        try:
            conv_dirs = [p for p in root.iterdir() if p.is_dir()]
        except OSError as exc:
            logger.warning("Could not list brain dir %s: %s", root, exc)
            continue

        for conv_dir in conv_dirs:
            logs_dir = conv_dir / ".system_generated" / "logs"
            full_path = logs_dir / "transcript_full.jsonl"
            compact_path = logs_dir / "transcript.jsonl"
            target = (
                full_path
                if full_path.exists()
                else (compact_path if compact_path.exists() else None)
            )
            if target is None:
                continue
            try:
                mtime = target.stat().st_mtime
                found.append((mtime, conv_dir.name, target))
            except OSError:
                continue

    found.sort(key=lambda item: item[0], reverse=True)
    return found


def parse_record(raw: dict[str, Any], conversation_id: str) -> dict[str, Any] | None:
    """Normalize a raw JSONL record into an internal message dict if displayable."""
    rec_type = str(raw.get("type") or "")
    if rec_type not in RELEVANT_TYPES:
        return None

    status = str(raw.get("status") or "")
    created_at = str(raw.get("created_at") or "")
    step_index = raw.get("step_index")

    content = _stringify_content(raw.get("content"))
    error_text = _stringify_content(raw.get("error"))
    error_code = raw.get("error_code")
    tool_names = _summarize_tool_calls(raw.get("tool_calls"))

    if rec_type == "ERROR_MESSAGE":
        display_text = error_text or content or f"Error ({error_code or 'unknown'})"
    elif rec_type == "PLANNER_RESPONSE":
        if content:
            display_text = content
        elif error_text:
            display_text = f"Error: {error_text}"
        elif tool_names:
            display_text = f"[Running tools: {', '.join(tool_names)}]"
        else:
            return None
    else:  # USER_INPUT
        cleaned = _clean_user_input(content)
        if not cleaned:
            return None
        display_text = cleaned

    return {
        "conversation_id": conversation_id,
        "step_index": step_index,
        "type": rec_type,
        "status": status,
        "created_at": created_at,
        "text": display_text,
        "tools": tool_names,
        "error_code": error_code,
        "model": raw.get("model"),
    }


def derive_status_from_raw(raw: dict[str, Any], current_status: str) -> str:
    """Compute high-level agent status (IDLE / RUNNING / ERROR) from a raw record."""
    rec_type = str(raw.get("type") or "")
    rec_status = str(raw.get("status") or "").upper()
    tool_calls = raw.get("tool_calls")

    if rec_type == "ERROR_MESSAGE" or rec_status == "ERROR":
        return "ERROR"
    if rec_status == "RUNNING":
        return "RUNNING"
    if rec_type == "USER_INPUT":
        return "RUNNING"
    if rec_status == "CANCELED":
        return "IDLE"
    if rec_type == "PLANNER_RESPONSE" and rec_status == "DONE":
        if tool_calls:
            return "RUNNING"
        return "IDLE"
    return current_status


@dataclass
class TranscriptWatcher:
    """Async poller that tails the active Antigravity transcript file."""

    on_event: EventCallback
    poll_interval: float = config.WATCHER_POLL_INTERVAL
    history_limit: int = config.RECENT_HISTORY_LIMIT

    active_path: Path | None = None
    active_conversation_id: str | None = None
    byte_offset: int = 0
    partial_line: str = ""
    agent_status: str = "IDLE"
    recent_messages: list[dict[str, Any]] = field(default_factory=list)
    _seen_artifacts: dict[str, float] = field(default_factory=dict)
    _task: asyncio.Task[None] | None = None
    _stop_event: asyncio.Event = field(default_factory=asyncio.Event)

    def _upsert_recent(self, msg: dict[str, Any]) -> None:
        """Append or update a message in recent_messages by (conversation_id, step_index, type)."""
        step = msg.get("step_index")
        if step is not None:
            for idx in range(len(self.recent_messages) - 1, -1, -1):
                existing = self.recent_messages[idx]
                if (
                    existing.get("conversation_id") == msg.get("conversation_id")
                    and existing.get("step_index") == step
                    and existing.get("type") == msg.get("type")
                ):
                    self.recent_messages[idx] = msg
                    return
        self.recent_messages.append(msg)
        if len(self.recent_messages) > self.history_limit:
            self.recent_messages = self.recent_messages[-self.history_limit :]

    def load_initial_context(self) -> None:
        """Load recent history from the latest transcript without emitting live events."""
        candidates = discover_transcript_files()
        if not candidates:
            logger.info("No transcript files found yet in brain directories.")
            self.agent_status = "IDLE"
            return

        _, conv_id, path = candidates[0]
        self._attach_file(conv_id, path, emit_new=False)
        self._seed_existing_artifacts()
        logger.info(
            "Attached to transcript %s (%d recent messages, status=%s, offset=%d)",
            path,
            len(self.recent_messages),
            self.agent_status,
            self.byte_offset,
        )

    def _attach_file(self, conv_id: str, path: Path, *, emit_new: bool) -> list[dict[str, Any]]:
        """Switch to a transcript file and parse its current contents."""
        self.active_conversation_id = conv_id
        self.active_path = path
        self.partial_line = ""
        self.recent_messages = []
        self.agent_status = "IDLE"
        emitted: list[dict[str, Any]] = []

        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            logger.warning("Failed to read transcript %s: %s", path, exc)
            self.byte_offset = 0
            return emitted

        self.byte_offset = len(raw_bytes)
        text = raw_bytes.decode("utf-8", errors="replace")
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                continue
            self.agent_status = derive_status_from_raw(raw, self.agent_status)
            msg = parse_record(raw, conv_id)
            if msg is not None:
                self._upsert_recent(msg)
                if emit_new:
                    emitted.append(msg)
        return emitted

    async def start(self) -> None:
        """Initialize context and start background polling task."""
        self.load_initial_context()
        self._stop_event.clear()
        self._task = asyncio.create_task(self._poll_loop(), name="transcript-watcher")

    async def stop(self) -> None:
        """Stop the background polling task cleanly."""
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def snapshot(self) -> dict[str, Any]:
        """Return current state snapshot for newly connected UI clients."""
        return {
            "status": self.agent_status,
            "conversation_id": self.active_conversation_id,
            "transcript_path": str(self.active_path) if self.active_path else None,
            "messages": list(self.recent_messages),
        }

    async def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self._poll_once()
            except Exception as exc:
                logger.exception("Error in transcript watcher poll: %s", exc)
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=self.poll_interval
                )
            except asyncio.TimeoutError:
                pass

    async def _poll_once(self) -> None:
        # 1. Check if a newer conversation transcript has become active
        candidates = discover_transcript_files()
        if candidates:
            latest_mtime, latest_conv_id, latest_path = candidates[0]
            if self.active_path is None:
                emitted = self._attach_file(latest_conv_id, latest_path, emit_new=True)
                await self.on_event(
                    {
                        "event": "conversation_switched",
                        "conversation_id": latest_conv_id,
                        "status": self.agent_status,
                        "messages": list(self.recent_messages),
                    }
                )
                for msg in emitted:
                    await self.on_event({"event": "message", "data": msg})
                return

            if latest_path != self.active_path:
                try:
                    current_mtime = self.active_path.stat().st_mtime
                except OSError:
                    current_mtime = 0.0
                if latest_mtime > current_mtime + 0.5:
                    logger.info("Switching active transcript to %s", latest_path)
                    self._attach_file(latest_conv_id, latest_path, emit_new=False)
                    self._seed_existing_artifacts()
                    await self.on_event(
                        {
                            "event": "conversation_switched",
                            "conversation_id": latest_conv_id,
                            "status": self.agent_status,
                            "messages": list(self.recent_messages),
                        }
                    )
                    return

        if self.active_path is None or self.active_conversation_id is None:
            return

        # 2. Read newly appended bytes from active transcript
        try:
            size = self.active_path.stat().st_size
        except OSError:
            return

        if size < self.byte_offset:
            # File was truncated or rewritten
            self.byte_offset = 0
            self.partial_line = ""

        if size == self.byte_offset:
            await self._scan_new_artifacts()
            return

        try:
            with self.active_path.open("rb") as fh:
                fh.seek(self.byte_offset)
                chunk = fh.read(size - self.byte_offset)
                self.byte_offset = fh.tell()
        except OSError as exc:
            logger.warning("Could not read appended bytes: %s", exc)
            return

        decoded = self.partial_line + chunk.decode("utf-8", errors="replace")
        lines = decoded.splitlines(keepends=True)
        self.partial_line = ""

        prev_status = self.agent_status

        for raw_line in lines:
            if not raw_line.endswith(("\n", "\r")):
                self.partial_line = raw_line
                continue
            line = raw_line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                continue

            self.agent_status = derive_status_from_raw(raw, self.agent_status)
            msg = parse_record(raw, self.active_conversation_id)
            if msg is not None:
                self._upsert_recent(msg)
                await self.on_event({"event": "message", "data": msg})

        if self.agent_status != prev_status:
            await self.on_event({"event": "status", "status": self.agent_status})

        await self._scan_new_artifacts()

    def _active_brain_dir(self) -> Path | None:
        if self.active_path is None:
            return None
        # active_path is <brain>/<conv_id>/.system_generated/logs/transcript*.jsonl
        try:
            return self.active_path.parent.parent.parent
        except Exception:
            return None

    def _seed_existing_artifacts(self) -> None:
        """Record mtimes of existing session images/reports so old files are not replayed."""
        self._seen_artifacts.clear()
        dirs_to_watch = [config.SCREENSHOTS_DIR]
        brain_dir = self._active_brain_dir()
        if brain_dir is not None and brain_dir.is_dir():
            dirs_to_watch.append(brain_dir)
        for d in dirs_to_watch:
            if not d.exists():
                continue
            try:
                for p in d.iterdir():
                    if p.is_file() and not p.name.startswith("."):
                        self._seen_artifacts[str(p)] = p.stat().st_mtime
            except OSError:
                continue

    async def _scan_new_artifacts(self) -> None:
        """Detect newly created/updated images or reports and push them live to clients."""
        img_exts = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
        rep_exts = {".md", ".html"}
        brain_dir = self._active_brain_dir()

        targets: list[tuple[Path, str]] = []
        if brain_dir is not None and brain_dir.is_dir():
            targets.append((brain_dir, "session"))
        if config.SCREENSHOTS_DIR.is_dir():
            targets.append((config.SCREENSHOTS_DIR, "screenshots"))

        for folder, kind in targets:
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for p in entries:
                if not p.is_file() or p.name.startswith("."):
                    continue
                ext = p.suffix.lower()
                if ext not in img_exts and ext not in rep_exts:
                    continue
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    continue
                key = str(p)
                prev = self._seen_artifacts.get(key)
                if prev is not None and mtime <= prev + 0.2:
                    continue
                self._seen_artifacts[key] = mtime

                if ext in img_exts:
                    url = (
                        f"/api/screenshots/{p.name}"
                        if kind == "screenshots"
                        else f"/api/session-media/{p.name}"
                    )
                    await self.on_event(
                        {
                            "event": "artifact_image",
                            "data": {
                                "filename": p.name,
                                "url": f"{url}?t={int(mtime)}",
                                "created_at": "",
                            },
                        }
                    )
                elif ext in rep_exts and kind == "session":
                    title = p.stem.replace("_", " ").replace("-", " ").title()
                    await self.on_event(
                        {
                            "event": "report_ready",
                            "data": {
                                "id": f"session:{p.name}",
                                "title": title,
                                "filename": p.name,
                                "url": f"/api/session-artifacts/{p.name}",
                                "download_url": f"/api/session-artifacts/{p.name}?download=1",
                            },
                        }
                    )
