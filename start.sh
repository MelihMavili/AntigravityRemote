#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PY="$PROJECT_DIR/.venv/bin/python"
SERVER_PY="$PROJECT_DIR/server.py"
PREFLIGHT_PY="$PROJECT_DIR/preflight.py"
LOG_DIR="$PROJECT_DIR/logs"
PID_FILE="$LOG_DIR/server.pid"

echo "========================================================"
echo "  Antigravity Remote - Secure Local Launcher"
echo "========================================================"

if [ ! -x "$VENV_PY" ]; then
    echo "[ERROR] Virtual environment not found: $VENV_PY"
    echo "[ERROR] Run ./install.sh first."
    exit 1
fi

mkdir -p "$LOG_DIR"

# 1. Prevent duplicate background instances
if [ -f "$PID_FILE" ]; then
    OLD_PID="$(tr -d '[:space:]' < "$PID_FILE" || true)"
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        CMD_CHECK="$(ps -p "$OLD_PID" -o args= 2>/dev/null || true)"
        if echo "$CMD_CHECK" | grep -q "server.py"; then
            echo "[INFO] Antigravity Remote server is already running (PID $OLD_PID)."
            echo "[INFO] URL: http://127.0.0.1:8765"
            exit 0
        fi
    fi
    rm -f "$PID_FILE"
fi

# 2. Ensure tailscale serve forwarding is active (idempotent)
TS_BIN=""
if command -v tailscale >/dev/null 2>&1; then
    TS_BIN="$(command -v tailscale)"
elif [ -x "/Applications/Tailscale.app/Contents/MacOS/Tailscale" ]; then
    TS_BIN="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
fi
if [ -n "$TS_BIN" ]; then
    if ! "$TS_BIN" serve status 2>/dev/null | grep -q "127.0.0.1:8765"; then
        echo "[INFO] Enabling tailscale serve for http://127.0.0.1:8765..."
        "$TS_BIN" serve --bg http://127.0.0.1:8765 >/dev/null 2>&1 || true
    fi
fi

# 3. Run preflight security & health check (aborts on CVE or localhost violation)
echo
"$VENV_PY" "$PREFLIGHT_PY"

# 4. Check Antigravity IDE CDP debugging port state
echo
IDE_PIDS="$(pgrep -fi "antigravity" || true)"
if [ -n "$IDE_PIDS" ]; then
    if ps aux | grep -i "antigravity" | grep -q -- "--remote-debugging-port=9222"; then
        echo "[OK] Antigravity IDE is already running with --remote-debugging-port=9222."
    else
        echo "[WARN] Antigravity IDE is already running WITHOUT --remote-debugging-port=9222."
        echo "[WARN] Live transcript monitoring will work, but sending prompts via CDP will be blocked"
        echo "[WARN] until you quit Antigravity IDE and relaunch it with ./start.sh."
    fi
else
    IDE_BIN="$("$VENV_PY" -c "import config; print(config.ANTIGRAVITY_EXE or '')")"
    if [ -n "$IDE_BIN" ] && [ -x "$IDE_BIN" ]; then
        echo "[INFO] Launching Antigravity IDE with strict localhost CDP on 127.0.0.1:9222..."
        nohup "$IDE_BIN" --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 >/dev/null 2>&1 &
    else
        echo "[WARN] Antigravity IDE binary not auto-detected."
        echo "[WARN] Launch it manually with --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1"
        echo "[WARN] or set ANTIGRAVITY_IDE_BIN=/path/to/antigravity-ide"
    fi
fi

# 5. Start local web server in background
echo
echo "[INFO] Starting Antigravity Remote server in background (127.0.0.1:8765)..."
nohup "$VENV_PY" "$SERVER_PY" >> "$LOG_DIR/app.log" 2>&1 &

sleep 2

if "$VENV_PY" -c "import urllib.request; op = urllib.request.build_opener(urllib.request.ProxyHandler({})); assert op.open('http://127.0.0.1:8765/api/status', timeout=3).status == 200" 2>/dev/null; then
    echo "[OK] Antigravity Remote is running!"
    echo "[OK] Local URL: http://127.0.0.1:8765"
    echo "[OK] Log file:  $LOG_DIR/app.log"
else
    echo "[WARN] Server did not respond yet on http://127.0.0.1:8765."
    echo "[WARN] Check log file: $LOG_DIR/app.log"
    exit 1
fi
