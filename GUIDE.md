# Step-by-Step User Guide

> **Language:** English Guide | [Türkçe Kılavuz](GUIDE.tr.md) | [README](README.md)

Complete setup and usage guide for **Antigravity Remote** across **Windows 11, Ubuntu/Linux, and macOS** with **Antigravity IDE, OpenCode, Claude Code, Codex CLI, and ChatGPT**.

---

## 1. Tailscale Setup (Private Tailnet)

All remote access stays strictly inside your private Tailscale network (`tailscale serve`); nothing is ever exposed to the public internet.

1. Install **Tailscale** on both your computer and your phone, signed into the **same account**.
   - **Windows / macOS:** https://tailscale.com/download
   - **Ubuntu / Linux:**
     ```bash
     curl -fsSL https://tailscale.com/install.sh | sh
     sudo tailscale up
     ```
2. In Tailscale **Admin Console → DNS**, enable:
   - **MagicDNS**
   - **HTTPS Certificates**
3. Expose the local panel privately to your tailnet:
   - **Windows PowerShell:**
     ```powershell
     tailscale serve --bg http://127.0.0.1:8765
     tailscale serve status
     ```
   - **Ubuntu / Linux / macOS:**
     ```bash
     sudo tailscale serve --bg http://127.0.0.1:8765
     tailscale serve status
     ```
   Each machine receives its own unique private URL (`https://<hostname>.<tailnet>.ts.net/`), so you can run it on multiple computers or VMs simultaneously without conflicts.

---

## 2. Project Installation

### Windows 11
```powershell
git clone https://github.com/MelihMavili/AntigravityRemote.git
cd AntigravityRemote
```
Double-click **`install.bat`** to create `.venv`, install pinned packages + `pip-audit`, generate local launchers, and optionally add Desktop shortcuts.

### Ubuntu / Linux / macOS
```bash
sudo apt update && sudo apt install -y git python3-venv   # Debian/Ubuntu
git clone https://github.com/MelihMavili/AntigravityRemote.git
cd AntigravityRemote
chmod +x install.sh start.sh stop.sh
./install.sh
```

---

## 3. Agent-Specific Setup

### A) Antigravity IDE
- **Windows:** Close any existing IDE window without CDP, then double-click **`Antigravity_Remote_Baslat.bat`**.
- **Linux / macOS:** Run `./start.sh`.

### B) OpenCode (v2 / v1)
1. Start OpenCode bound strictly to localhost:
   ```bash
   opencode serve --hostname 127.0.0.1 --port 4096
   ```
   *(Optional: set a fixed password via `OPENCODE_SERVER_PASSWORD="your_password"`.)*
2. Start Antigravity Remote with the matching password (if OpenCode printed one):
   - **Linux / macOS:**
     ```bash
     ./stop.sh
     OPENCODE_SERVER_PASSWORD="YOUR_OPENCODE_PASSWORD" REMOTE_DEFAULT_PROVIDER=opencode ./start.sh
     ```
   - **Windows PowerShell:**
     ```powershell
     $env:OPENCODE_SERVER_PASSWORD="YOUR_OPENCODE_PASSWORD"
     $env:REMOTE_DEFAULT_PROVIDER="opencode"
     .\Antigravity_Remote_Baslat.bat
     ```
3. On your phone, open **☰ → Active Agent → OpenCode (127.0.0.1)** and verify the green **`OC OK`** badge.

### C) Claude Code (CLI)
```bash
npm install -g @anthropic-ai/claude-code
claude   # Sign in once, then Ctrl+C
```
Select **Claude Code (CLI)** in the **☰** menu. Set `AGENT_WORKDIR` to target a specific project folder.

### D) OpenAI Codex (CLI)
```bash
npm install -g @openai/codex
codex login
```
Select **Codex (CLI)** in the **☰** menu.

### E) ChatGPT (Browser CDP — No API Key Required)
```bash
chrome --remote-debugging-port=9223 --remote-debugging-address=127.0.0.1
```
Sign into `chatgpt.com` in that browser window, then select **ChatGPT (Browser CDP)** in the **☰** menu.

---

## 4. Troubleshooting

- **`HTTP 502 Bad Gateway` on phone:** Tailscale reached your computer, but `server.py` on `127.0.0.1:8765` is not running yet. Start it via `./start.sh` or `Antigravity_Remote_Baslat.bat` and inspect `logs/app.log` if needed.
- **`OC OFF` badge:** Verify OpenCode is listening on `127.0.0.1:4096` and check `curl -s http://127.0.0.1:8765/api/status` for the exact error detail (e.g., `HTTP 401` when `OPENCODE_SERVER_PASSWORD` is missing).
- **Locked Screen (`Win+L`):** Chat, approvals, OpenCode, Claude Code, Codex, and IDE CDP capture all work while locked. Only Windows external desktop/window capture requires an unlocked session. Disable automatic **Sleep** while plugged in for long unattended runs.
