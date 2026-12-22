#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$PROJECT_DIR/logs/server.pid"

echo "========================================================"
echo "  Antigravity Remote - Stop Background Server"
echo "========================================================"

STOPPED=0

if [ -f "$PID_FILE" ]; then
    PID="$(tr -d '[:space:]' < "$PID_FILE" || true)"
    if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        CMD_CHECK="$(ps -p "$PID" -o args= 2>/dev/null || true)"
        if echo "$CMD_CHECK" | grep -q "server.py"; then
            kill "$PID" 2>/dev/null || true
            sleep 1
            if kill -0 "$PID" 2>/dev/null; then
                kill -9 "$PID" 2>/dev/null || true
            fi
            echo "[OK] Stopped Antigravity Remote server (PID $PID)."
            STOPPED=1
        fi
    fi
    rm -f "$PID_FILE"
fi

# Fallback: stop any remaining process running this exact server.py path
MATCHING_PIDS="$(pgrep -f "$PROJECT_DIR/server.py" || true)"
for P in $MATCHING_PIDS; do
    if kill -0 "$P" 2>/dev/null; then
        kill "$P" 2>/dev/null || true
        echo "[OK] Stopped Antigravity Remote server (PID $P)."
        STOPPED=1
    fi
done

if [ "$STOPPED" -eq 0 ]; then
    echo "[INFO] Antigravity Remote server is not currently running."
fi
