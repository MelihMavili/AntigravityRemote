"""Central configuration for Antigravity Remote.

Security invariant: both the web server and the CDP endpoint MUST bind
strictly to 127.0.0.1. Never change these hosts to 0.0.0.0 or a LAN IP.
"""

from __future__ import annotations

from pathlib import Path

# Strict localhost bindings (NON-NEGOTIABLE)
SERVER_HOST: str = "127.0.0.1"
SERVER_PORT: int = 8765

CDP_HOST: str = "127.0.0.1"
CDP_PORT: int = 9222

# Paths
PROJECT_DIR: Path = Path(__file__).resolve().parent
STATIC_DIR: Path = PROJECT_DIR / "static"
SELECTORS_PATH: Path = PROJECT_DIR / "selectors.json"
REQUIREMENTS_PATH: Path = PROJECT_DIR / "requirements.txt"
LOG_DIR: Path = PROJECT_DIR / "logs"
LOG_FILE: Path = LOG_DIR / "app.log"
PID_FILE: Path = LOG_DIR / "server.pid"
REPORTS_DIR: Path = PROJECT_DIR / "reports"
SCREENSHOTS_DIR: Path = REPORTS_DIR / "screenshots"

# Antigravity transcript roots
BRAIN_DIRS: list[Path] = [
    Path.home() / ".gemini" / "antigravity" / "brain",
    Path.home() / ".gemini" / "antigravity-ide" / "brain",
]

# Discovered Antigravity IDE executable on this Windows machine
ANTIGRAVITY_EXE: Path = (
    Path.home()
    / "AppData"
    / "Local"
    / "Programs"
    / "Antigravity IDE"
    / "Antigravity IDE.exe"
)

# Watcher and UI tuning
RECENT_HISTORY_LIMIT: int = 40
WATCHER_POLL_INTERVAL: float = 0.75
CDP_STATUS_POLL_INTERVAL: float = 5.0
ACTION_POLL_INTERVAL: float = 1.5
MAX_PROMPT_LENGTH: int = 16000

# Local web app preview proxy (Layer C): strictly 127.0.0.1 only, never self or CDP port
PREVIEW_MIN_PORT: int = 1024
PREVIEW_MAX_PORT: int = 65535
PREVIEW_BLOCKED_PORTS: set[int] = {SERVER_PORT, CDP_PORT}


def assert_localhost_only() -> None:
    """Verify that server and CDP hosts are strictly 127.0.0.1."""
    if SERVER_HOST != "127.0.0.1":
        raise RuntimeError(
            f"Security violation: SERVER_HOST must be '127.0.0.1', got {SERVER_HOST!r}"
        )
    if CDP_HOST != "127.0.0.1":
        raise RuntimeError(
            f"Security violation: CDP_HOST must be '127.0.0.1', got {CDP_HOST!r}"
        )
