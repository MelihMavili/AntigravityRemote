# Antigravity Remote

> **Language:** English | [Türkçe](README.tr.md)

Lightweight, security-first, self-hosted remote monitoring and control web panel for Antigravity IDE on Windows 11, accessed exclusively over your private Tailscale network (`tailscale serve`).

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
- **One-Click Windows Launchers:** Background windowless startup (`pythonw.exe`) and safe process-targeted shutdown.

## Security Model

- **Zero third-party messaging platforms** (no Telegram, no external relays).
- **Strict localhost binding only:** both the web server (`127.0.0.1:8765`) and Antigravity IDE CDP (`127.0.0.1:9222`) bind strictly to `127.0.0.1` (never `0.0.0.0`).
- **Private tailnet access only:** exposed solely via `tailscale serve --bg http://127.0.0.1:8765` (never public internet).

## Prerequisites

- Windows 11 with **Python 3.11+** installed (`Add python.exe to PATH` enabled)
- **Antigravity IDE** installed on Windows
- **Tailscale** installed on both your Windows PC and your phone, signed into the **same account**, with **MagicDNS** and **HTTPS Certificates** enabled in the Tailscale Admin Console

## One-Click Installation (Windows 11)

1. **Download or clone this repository:**
   ```powershell
   git clone https://github.com/MelihMavili/AntigravityRemote.git
   cd AntigravityRemote
   ```
   *(Or click **Code → Download ZIP** on GitHub and extract it to a folder of your choice.)*

2. **Run the installer:**
   Double-click **`install.bat`**. It automatically:
   - Creates an isolated `.venv` and installs the pinned packages from `requirements.txt` + `pip-audit`
   - Generates your personalized `Antigravity_Remote_Baslat.bat` and `Antigravity_Remote_Durdur.bat` with your folder path
   - Offers to copy both launchers to your Desktop
   - Enables `tailscale serve --bg http://127.0.0.1:8765` and displays your private `https://<device>.<tailnet>.ts.net/` URL
   - Runs `preflight.py` to verify security and health

3. **Launch:**
   - Close Antigravity IDE if it is already open (without the debug port).
   - Double-click **`Antigravity_Remote_Baslat.bat`** (on your Desktop or in the project folder).

4. **Open on your phone:**
   - Make sure Tailscale is connected on your phone.
   - Open your private `https://<device>.<tailnet>.ts.net/` URL in Chrome.
   - Tap **Add to Home Screen** to install as a dark-mode PWA.

## Updating Selectors After an IDE Update

All DOM selectors live in `selectors.json`. If a future Antigravity IDE update changes the chat UI, run:
```powershell
.\.venv\Scripts\python.exe inspect_cdp.py
```
It will inspect your live IDE over `127.0.0.1:9222` and print the active input and submit button selectors.

## License

MIT License — see [LICENSE](LICENSE).
