"""Central configuration for Antigravity Remote.

Security invariant: both the web server and the CDP endpoint MUST bind
strictly to 127.0.0.1. Never change these hosts to 0.0.0.0 or a LAN IP.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# Strict localhost bindings (NON-NEGOTIABLE)
SERVER_HOST: str = "127.0.0.1"
SERVER_PORT: int = 8765

CDP_HOST: str = "127.0.0.1"
CDP_PORT: int = 9222

OPENCODE_HOST: str = "127.0.0.1"
OPENCODE_PORT: int = int(os.environ.get("OPENCODE_PORT", "4096"))
OPENCODE_USERNAME: str = os.environ.get("OPENCODE_SERVER_USERNAME", "opencode")
OPENCODE_PASSWORD: str = os.environ.get("OPENCODE_SERVER_PASSWORD", "")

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

# Antigravity transcript roots (same layout on Windows, macOS, and Linux)
BRAIN_DIRS: list[Path] = [
    Path.home() / ".gemini" / "antigravity" / "brain",
    Path.home() / ".gemini" / "antigravity-ide" / "brain",
]


def detect_antigravity_executable() -> Path | None:
    """Locate Antigravity IDE executable on Windows, macOS, or Linux."""
    override = os.environ.get("ANTIGRAVITY_IDE_BIN", "").strip()
    if override:
        p = Path(override).expanduser()
        if p.exists():
            return p

    candidates: list[Path] = []
    if sys.platform == "win32":
        local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        candidates = [
            local_app / "Programs" / "Antigravity IDE" / "Antigravity IDE.exe",
            local_app / "Programs" / "Antigravity" / "Antigravity.exe",
        ]
    elif sys.platform == "darwin":
        candidates = [
            Path("/Applications/Antigravity IDE.app/Contents/MacOS/Antigravity IDE"),
            Path("/Applications/Antigravity.app/Contents/MacOS/Antigravity"),
            Path.home() / "Applications" / "Antigravity IDE.app" / "Contents" / "MacOS" / "Antigravity IDE",
            Path.home() / "Applications" / "Antigravity.app" / "Contents" / "MacOS" / "Antigravity",
        ]
    else:
        for name in ("antigravity-ide", "antigravity"):
            found = shutil.which(name)
            if found:
                return Path(found)
        candidates = [
            Path("/usr/bin/antigravity-ide"),
            Path("/usr/bin/antigravity"),
            Path("/opt/Antigravity IDE/antigravity-ide"),
            Path.home() / ".local" / "bin" / "antigravity-ide",
        ]

    for c in candidates:
        if c.exists():
            return c
    return None


ANTIGRAVITY_EXE: Path | None = detect_antigravity_executable()

# Watcher and UI tuning
RECENT_HISTORY_LIMIT: int = 40
WATCHER_POLL_INTERVAL: float = 0.75
CDP_STATUS_POLL_INTERVAL: float = 5.0
ACTION_POLL_INTERVAL: float = 1.5
MAX_PROMPT_LENGTH: int = 16000

# Local web app preview proxy (Layer C): strictly 127.0.0.1 only, never self or CDP port
PREVIEW_MIN_PORT: int = 1024
PREVIEW_MAX_PORT: int = 65535
PREVIEW_BLOCKED_PORTS: set[int] = {SERVER_PORT, CDP_PORT, OPENCODE_PORT}


def assert_localhost_only() -> None:
    """Verify that server, CDP, and OpenCode hosts are strictly 127.0.0.1."""
    if SERVER_HOST != "127.0.0.1":
        raise RuntimeError(
            f"Security violation: SERVER_HOST must be '127.0.0.1', got {SERVER_HOST!r}"
        )
    if CDP_HOST != "127.0.0.1":
        raise RuntimeError(
            f"Security violation: CDP_HOST must be '127.0.0.1', got {CDP_HOST!r}"
        )
    if OPENCODE_HOST != "127.0.0.1":
        raise RuntimeError(
            f"Security violation: OPENCODE_HOST must be '127.0.0.1', got {OPENCODE_HOST!r}"
        )
