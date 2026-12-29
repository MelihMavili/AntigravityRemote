"""Provider adapters for local coding agents (Antigravity, OpenCode, Claude Code, Codex)."""

from providers.antigravity import AntigravityProvider
from providers.base import BaseProvider, EventCallback
from providers.claude_code import ClaudeCodeProvider
from providers.codex_cli import CodexCLIProvider
from providers.opencode import OpenCodeProvider

__all__ = [
    "AntigravityProvider",
    "BaseProvider",
    "ClaudeCodeProvider",
    "CodexCLIProvider",
    "EventCallback",
    "OpenCodeProvider",
]
