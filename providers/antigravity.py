"""Antigravity IDE provider (TranscriptWatcher + local CDP 127.0.0.1:9222)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import cdp_injector
import config
from providers.base import BaseProvider, EventCallback
from transcript_watcher import TranscriptWatcher

logger = logging.getLogger("antigravity_remote.provider.antigravity")


class AntigravityProvider(BaseProvider):
    id = "antigravity"
    display_name = "Antigravity IDE"
    badge_prefix = "CDP"

    def __init__(self, on_event: EventCallback) -> None:
        super().__init__(on_event)
        self.watcher = TranscriptWatcher(on_event=self.emit)
        self.cdp_health: dict[str, Any] = {
            "reachable": False,
            "matched_input_selector": None,
            "matched_submit_selector": None,
            "error": "Not checked yet",
        }
        self.pending_actions: list[dict[str, Any]] = []
        self.selected_model: str = ""
        self.selected_effort: str = ""
        self.cached_models: list[dict[str, Any]] = []
        self.selected_project: str = ""
        self._cdp_task: asyncio.Task[None] | None = None
        self._action_task: asyncio.Task[None] | None = None

    def public_health(self) -> dict[str, Any]:
        return {
            "prefix": self.badge_prefix,
            "reachable": bool(self.cdp_health.get("reachable")),
            "ready": bool(
                self.cdp_health.get("reachable")
                and self.cdp_health.get("matched_input_selector")
            ),
            "target_title": (self.cdp_health.get("matched_target") or {}).get("title"),
            "input_selector": self.cdp_health.get("matched_input_selector"),
            "error": self.cdp_health.get("error"),
        }

    async def refresh_health(self) -> dict[str, Any]:
        prev = self.public_health()
        self.cdp_health = await cdp_injector.check_cdp_health(timeout=2.5)
        curr = self.public_health()
        if curr != prev:
            await self.emit({"event": "cdp_status", "cdp": curr})
        return curr

    async def refresh_actions(self) -> list[dict[str, Any]]:
        if not self.cdp_health.get("reachable"):
            new_actions: list[dict[str, Any]] = []
        else:
            try:
                new_actions = await cdp_injector.get_pending_actions(timeout=2.5)
            except Exception as exc:
                logger.debug("Action scan error: %s", exc)
                new_actions = []

        if new_actions != self.pending_actions:
            self.pending_actions = new_actions
            await self.emit({"event": "actions", "actions": new_actions})
        return self.pending_actions

    def get_cached_actions(self) -> list[dict[str, Any]]:
        return list(self.pending_actions)

    async def _cdp_poll_loop(self) -> None:
        while True:
            try:
                await self.refresh_health()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("CDP poll error: %s", exc)
            await asyncio.sleep(config.CDP_STATUS_POLL_INTERVAL)

    async def _action_poll_loop(self) -> None:
        while True:
            try:
                await self.refresh_actions()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Action poll error: %s", exc)
            await asyncio.sleep(config.ACTION_POLL_INTERVAL)

    async def start(self) -> None:
        await self.watcher.start()
        self._cdp_task = asyncio.create_task(
            self._cdp_poll_loop(), name="antigravity-cdp-poller"
        )
        self._action_task = asyncio.create_task(
            self._action_poll_loop(), name="antigravity-action-poller"
        )

    async def stop(self) -> None:
        for task in (self._cdp_task, self._action_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._cdp_task = None
        self._action_task = None
        await self.watcher.stop()

    def snapshot(self) -> dict[str, Any]:
        return self.watcher.snapshot()

    async def send_prompt(self, prompt_text: str) -> dict[str, Any]:
        return await cdp_injector.send_prompt(prompt_text)

    async def click_action(
        self, label: str, index: int = 0, action_id: str | None = None
    ) -> dict[str, Any]:
        res = await cdp_injector.click_action_button(label=label, index=index)
        await asyncio.sleep(0.35)
        await self.refresh_actions()
        return res

    async def list_models(self) -> list[dict[str, Any]]:
        try:
            current, current_effort, models = await cdp_injector.list_antigravity_models(timeout=4.0)
            if current:
                self.selected_model = current
            if current_effort:
                self.selected_effort = current_effort
            if models:
                self.cached_models = models
        except Exception as exc:
            logger.debug("Antigravity list_models failed: %s", exc)
        return list(self.cached_models)

    def get_selected_model(self) -> str:
        return self.selected_model

    def get_effort_options(self) -> list[str]:
        return ["Low", "Medium", "High", "Extra High"]

    def get_selected_effort(self) -> str:
        return self.selected_effort

    async def set_model(self, model_id: str, effort: str = "") -> str:
        target_model = model_id.strip() or self.selected_model
        if not target_model:
            return self.selected_model
        target_effort = effort.strip() or self.selected_effort
        selected = await cdp_injector.select_antigravity_model(
            target_model, effort=target_effort
        )
        self.selected_model = target_model
        if target_effort:
            self.selected_effort = target_effort
        return selected

    async def list_projects(self) -> list[dict[str, str]]:
        from pathlib import Path

        items: list[dict[str, str]] = []
        seen: set[str] = set()

        def _add(path_str: str, tag: str = "") -> None:
            norm = str(Path(path_str))
            key = norm.lower()
            if key in seen:
                return
            seen.add(key)
            name = Path(norm).name or norm
            label = f"{name} ({tag})" if tag else name
            items.append({"path": norm, "label": label})

        try:
            workspaces = await cdp_injector.list_antigravity_workspaces(timeout=3.0)
            for w in workspaces:
                _add(w["path"], "open")
            if workspaces and not self.selected_project:
                self.selected_project = str(Path(workspaces[0]["path"]))
        except Exception:
            pass

        # Also include sibling project folders from parent directory (e.g. Projects/*)
        base_dir = Path(self.selected_project) if self.selected_project else config.PROJECT_DIR
        if not self.selected_project:
            _add(str(base_dir))
            self.selected_project = str(base_dir)

        parent = base_dir.parent
        if parent.is_dir():
            try:
                siblings = sorted(
                    (p for p in parent.iterdir() if p.is_dir() and not p.name.startswith(".")),
                    key=lambda p: p.name.lower(),
                )
                for sib in siblings[:25]:
                    _add(str(sib))
            except OSError:
                pass
        return items

    def get_selected_project(self) -> str:
        return self.selected_project

    async def set_project(self, directory: str) -> str:
        import os
        import subprocess

        target = os.path.expanduser(directory.strip())
        if not target or not os.path.isdir(target):
            raise ValueError(f"Directory does not exist: {target!r}")
        self.selected_project = target
        # Open the folder in Antigravity IDE (reuses CDP debug session)
        if config.ANTIGRAVITY_EXE and config.ANTIGRAVITY_EXE.exists():
            subprocess.Popen(
                [str(config.ANTIGRAVITY_EXE), target],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return self.selected_project
