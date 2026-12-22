#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "========================================================"
echo "  Antigravity Remote - Linux / macOS Installer"
echo "========================================================"
echo "[INFO] Install directory: $PROJECT_DIR"
echo

# 1. Check Python 3
PYTHON_BIN=""
if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
else
    echo "[ERROR] Python 3.11+ was not found in PATH."
    echo "[ERROR] Install Python 3 (e.g., 'brew install python' on macOS or 'sudo apt install python3 python3-venv' on Debian/Ubuntu)."
    exit 1
fi
echo "[OK] Found $($PYTHON_BIN --version 2>&1)"

# 2. Create virtual environment
if [ ! -x "$PROJECT_DIR/.venv/bin/python" ]; then
    echo
    echo "[1/4] Creating isolated Python virtual environment (.venv)..."
    "$PYTHON_BIN" -m venv "$PROJECT_DIR/.venv"
else
    echo "[1/4] Virtual environment (.venv) already exists."
fi

VENV_PY="$PROJECT_DIR/.venv/bin/python"

# 3. Install pinned dependencies and pip-audit
echo
echo "[2/4] Installing pinned dependencies and pip-audit..."
"$VENV_PY" -m pip install --disable-pip-version-check -r "$PROJECT_DIR/requirements.txt"
"$VENV_PY" -m pip install --disable-pip-version-check pip-audit

# Ensure launcher scripts are executable
chmod +x "$PROJECT_DIR/install.sh" "$PROJECT_DIR/start.sh" "$PROJECT_DIR/stop.sh"

# 4. Check Tailscale and enable tailscale serve
echo
echo "[3/4] Checking Tailscale..."
TS_BIN=""
if command -v tailscale >/dev/null 2>&1; then
    TS_BIN="$(command -v tailscale)"
elif [ -x "/Applications/Tailscale.app/Contents/MacOS/Tailscale" ]; then
    TS_BIN="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
fi

if [ -n "$TS_BIN" ]; then
    echo "[INFO] Enabling private Tailscale Serve for http://127.0.0.1:8765..."
    "$TS_BIN" serve --bg http://127.0.0.1:8765 || true
    echo
    "$TS_BIN" serve status || true
else
    echo "[WARN] Tailscale CLI was not found on this machine."
    echo "[WARN] To access the panel privately from your phone:"
    echo "       1. Install Tailscale on this computer and your phone: https://tailscale.com/download"
    echo "       2. Sign in with the same account on both devices."
    echo "       3. Enable MagicDNS and HTTPS Certificates in Tailscale Admin Console."
    echo "       4. Run: tailscale serve --bg http://127.0.0.1:8765"
fi

# 5. Run preflight security check
echo
echo "[4/4] Running preflight security check..."
"$VENV_PY" "$PROJECT_DIR/preflight.py" || true

echo
echo "========================================================"
echo "  Installation Complete!"
echo "========================================================"
echo "Next steps:"
echo "  1. Close Antigravity IDE if it is currently open."
echo "  2. Run: ./start.sh"
echo "  3. Open your private https://<device>.<tailnet>.ts.net/ URL on your phone."
echo "  4. To stop the background server later, run: ./stop.sh"
