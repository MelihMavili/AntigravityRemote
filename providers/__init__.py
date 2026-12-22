"""Provider adapters for Antigravity Remote (Antigravity IDE, OpenCode, etc.)."""

from providers.antigravity import AntigravityProvider
from providers.base import BaseProvider, EventCallback
from providers.opencode import OpenCodeProvider

__all__ = [
    "AntigravityProvider",
    "BaseProvider",
    "EventCallback",
    "OpenCodeProvider",
]
