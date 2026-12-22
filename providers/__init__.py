"""Provider adapters for Antigravity Remote (Antigravity, OpenCode, Claude Code, Codex, ChatGPT)."""

from providers.antigravity import AntigravityProvider
from providers.base import BaseProvider, EventCallback
from providers.chatgpt_web import ChatGPTWebProvider
from providers.claude_code import ClaudeCodeProvider
from providers.codex_cli import CodexCLIProvider
from providers.opencode import OpenCodeProvider

__all__ = [
    "AntigravityProvider",
    "BaseProvider",
    "ChatGPTWebProvider",
    "ClaudeCodeProvider",
    "CodexCLIProvider",
    "EventCallback",
    "OpenCodeProvider",
]
