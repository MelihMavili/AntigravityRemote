"""Base provider interface for remote-controlled coding agents."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Awaitable, Callable

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


class BaseProvider(ABC):
    """Common interface implemented by Antigravity, OpenCode, and future adapters."""

    id: str = ""
    display_name: str = ""
    badge_prefix: str = "LINK"

    def __init__(self, on_event: EventCallback) -> None:
        self._on_event = on_event

    async def emit(self, payload: dict[str, Any]) -> None:
        await self._on_event(self.id, payload)

    @abstractmethod
    async def start(self) -> None:
        """Start background watchers / SSE streams."""

    @abstractmethod
    async def stop(self) -> None:
        """Stop background tasks cleanly."""

    @abstractmethod
    def snapshot(self) -> dict[str, Any]:
        """Return {status, conversation_id, messages}."""

    @abstractmethod
    def public_health(self) -> dict[str, Any]:
        """Return {reachable, ready, prefix, error, ...}."""

    @abstractmethod
    async def refresh_health(self) -> dict[str, Any]:
        """Actively probe backend connectivity and return public_health."""

    @abstractmethod
    async def send_prompt(self, prompt_text: str) -> dict[str, Any]:
        """Send a prompt to the active session."""

    @abstractmethod
    def get_cached_actions(self) -> list[dict[str, Any]]:
        """Return currently cached pending approval actions."""

    @abstractmethod
    async def refresh_actions(self) -> list[dict[str, Any]]:
        """Actively refresh pending approval actions."""

    @abstractmethod
    async def click_action(
        self, label: str, index: int = 0, action_id: str | None = None
    ) -> dict[str, Any]:
        """Approve or reject a pending action."""

    async def list_models(self) -> list[dict[str, Any]]:
        """Optional: return available models [{id, label}] for this provider."""
        return []

    def get_selected_model(self) -> str:
        """Optional: return currently selected model id (empty string = default)."""
        return ""

    def get_effort_options(self) -> list[str]:
        """Optional: return supported reasoning/effort levels (e.g. Low, Medium, High, Extra High)."""
        return []

    def get_selected_effort(self) -> str:
        """Optional: return currently selected effort level."""
        return ""

    async def set_model(self, model_id: str, effort: str = "") -> str:
        """Optional: select active model id (and optional effort) for subsequent prompts."""
        return ""

    async def list_projects(self) -> list[dict[str, str]]:
        """Optional: return available project directories [{path, label}]."""
        return []

    def get_selected_project(self) -> str:
        """Optional: return active project directory path."""
        return ""

    async def set_project(self, directory: str) -> str:
        """Optional: switch active project directory."""
        return ""
