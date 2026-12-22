# Antigravity Remote

> **Language:** English | [Türkçe](README.tr.md) | **Detailed Guide:** [GUIDE.md](GUIDE.md) | [GUIDE.tr.md](GUIDE.tr.md)

Lightweight, security-first, self-hosted remote monitoring and control web panel for Antigravity IDE on **Windows 11, macOS, and Linux**, accessed exclusively over your private Tailscale network (`tailscale serve`).

## Features

- **Live Transcript Monitoring:** Watches Antigravity IDE transcripts (`transcript_full.jsonl` / `transcript.jsonl`) and streams `USER_INPUT`, `PLANNER_RESPONSE`, `ERROR_MESSAGE`, and `IDLE / RUNNING / ERROR` status transitions in real time without replaying old history as new notifications.
- **Direct Prompt Injection & Remote Approvals via Local CDP:** Connects strictly to `127.0.0.1:9222` over Chrome DevTools Protocol to inject prompts and surface live IDE approval buttons (`Run`, `Allow`, `Accept`, `Reject`, `Cancel`) directly on your phone.
- **Live IDE, Desktop Window & Local App Preview (`Live IDE & Preview` menu):**
  - Capture Antigravity IDE/Chat via CDP (`Page.captureScreenshot`), **or** list and capture any open Windows desktop window (e.g. Python/Tkinter, PyQt, Electron) or full screen using zero-dependency Win32 APIs.
  - Includes a lightweight **Live Watch** interval toggle (`2s / 3s / 5s`) that streams frames in memory without filling disk, plus one-tap **Save Snapshot**.
  - Preview local web dev servers (`127.0.0.1:<port>`) safely over Tailscale with automatic HTML root-relative asset path rewriting.
  - *Note:* Windows desktop/window capture requires an **unlocked Windows session** (when locked with `Win+L`, Windows DWM suspends desktop rendering and captures may appear black). IDE/Chat CDP capture and chat monitoring continue working even while locked.
- **Standalone Visual HTML Reports (`Reports` tab):** Generate and archive self-contained dark-mode HTML reports bundling captured screenshots, `git diff --stat`, and recent session activity — viewable in-browser or downloadable as a single `.html` file.
- **Mobile-First Dark PWA:** Clean, zero-CDN web interface with `manifest.json` so you can "Add to Home Screen" on Android.
- **Automatic Startup Security Gate (`preflight.py`):** Runs `pip-audit -r requirements.txt` before launch (aborts if any CVE is found), verifies strict `127.0.0.1` binding, and checks CDP selectors & Tailscale status.
- **One-Click Launchers:** Windows `.bat` launchers (`pythonw.exe`) and Linux/macOS shell scripts (`install.sh`, `start.sh`, `stop.sh`) with safe process-targeted shutdown.

## Security Model

- **Zero third-party messaging platforms** (no Telegram, no external relays).
- **Strict localhost binding only:** both the web server (`127.0.0.1:8765`) and Antigravity IDE CDP (`127.0.0.1:9222`) bind strictly to `127.0.0.1` (never `0.0.0.0`).
- **Private tailnet access only:** exposed solely via `tailscale serve --bg http://127.0.0.1:8765` (never public internet).

## Prerequisites

- **Windows 11, macOS, or Linux** with **Python 3.11+** installed
- **Antigravity IDE** installed
- **Tailscale** installed on both your computer and your phone, signed into the **same account**, with **MagicDNS** and **HTTPS Certificates** enabled in the Tailscale Admin Console

## Installation

### Option A — Windows 11 (One-Click)

1. **Download or clone this repository:**
   ```powershell
   git clone https://github.com/MelihMavili/AntigravityRemote.git
   cd AntigravityRemote
   ```
   *(Or click **Code → Download ZIP** on GitHub and extract it to a folder of your choice.)*

2. **Run the installer:**
   Double-click **`install.bat`**. It automatically creates `.venv`, installs pinned dependencies + `pip-audit`, generates your local `.bat` launchers, optionally copies them to your Desktop, enables `tailscale serve`, and runs `preflight.py`.

3. **Launch & Stop:**
   - Close Antigravity IDE if it is open without the debug port, then double-click **`Antigravity_Remote_Baslat.bat`**.
   - Stop anytime with **`Antigravity_Remote_Durdur.bat`**.

### Option B — Linux & macOS

1. **Clone and install:**
   ```bash
   git clone https://github.com/MelihMavili/AntigravityRemote.git
   cd AntigravityRemote
   chmod +x install.sh start.sh stop.sh
   ./install.sh
   ```

2. **Launch & Stop:**
   ```bash
   ./start.sh   # Runs preflight.py, launches IDE with CDP if closed, starts server in background
   ./stop.sh    # Cleanly stops only Antigravity Remote's background server
   ```
   *(If Antigravity IDE is installed in a custom path or AppImage on Linux, set `export ANTIGRAVITY_IDE_BIN=/path/to/antigravity-ide` before running `./start.sh`.)*

3. **Open on your phone:**
   - Make sure Tailscale is connected on your phone.
   - Open your private `https://<device>.<tailnet>.ts.net/` URL in Chrome/Safari.
   - Tap **Add to Home Screen** to install as a dark-mode PWA.

*(Note: Win32 external desktop window capture is currently Windows-only; live chat, prompt injection, remote approvals, IDE CDP capture, visual reports, and local web app preview work across Windows, macOS, and Linux.)*

## Supported Agents (Multi-Provider Switcher)

Tap the **☰** menu on your phone under **Active Agent** to switch live between any connected backend (no server restart needed):

| Agent | How it connects | Setup on your computer |
| :--- | :--- | :--- |
| **Antigravity IDE** | Local Transcripts + CDP (`127.0.0.1:9222`) | Launched automatically by `Antigravity_Remote_Baslat.bat` / `./start.sh` |
| **OpenCode** | Local REST + SSE (`127.0.0.1:4096`) | Run `opencode serve --hostname 127.0.0.1 --port 4096` *(optional: `OPENCODE_SERVER_PASSWORD`, `OPENCODE_PORT`)* |
| **Claude Code (CLI)** | Local `claude -p --output-format stream-json` | Install Anthropic `claude` CLI in `PATH` *(optional: `CLAUDE_BIN`, `AGENT_WORKDIR`)* |
| **Codex (CLI)** | Local `codex exec --json` | Install OpenAI `codex` CLI in `PATH` *(optional: `CODEX_BIN`, `AGENT_WORKDIR`)* |
| **ChatGPT (Browser CDP)** | Local Chrome/Edge CDP (`127.0.0.1:9223`) | Launch Chrome/Edge with `--remote-debugging-port=9223 --remote-debugging-address=127.0.0.1` and open `chatgpt.com` *(optional: `CHATGPT_CDP_PORT`)* |

*(You can also set `REMOTE_DEFAULT_PROVIDER=opencode` — or `claude_code`, `codex_cli`, `chatgpt_web` — before starting the server.)*

## Updating Selectors After an IDE Update

All DOM selectors live in `selectors.json`. If a future Antigravity IDE update changes the chat UI, run:
```powershell
.\.venv\Scripts\python.exe inspect_cdp.py
```
It will inspect your live IDE over `127.0.0.1:9222` and print the active input and submit button selectors.

## License

MIT License — see [LICENSE](LICENSE).
